from __future__ import annotations
import copy
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from reviewlab import evaluation
from reviewlab.adapters import TOOLS, cli_command, execute_tool, run_cli
from reviewlab.domain import DomainError, fingerprint, normalize_finding, parse_findings
from reviewlab.platform import Platform
from reviewlab.server import WorkbenchServer

RAW = {
    "path": "calculator.py", "side": "head", "start_line": 2, "end_line": 2,
    "title": "Zero divisor is no longer guarded",
    "description": "Calling divide(4, 0) now raises ZeroDivisionError instead of returning None.",
    "category": "correctness", "severity": "high", "context_level": "file",
    "evidence": [{"path": "calculator.py", "side": "base", "start_line": 2, "reason": "Previous zero guard"}]
}
RESULT = json.dumps({"summary": "One concrete regression.", "findings": [RAW]})

def git(repo, *args):
    return subprocess.run(["git", "-c", "commit.gpgSign=false", "-c", "core.hooksPath=",
                           "-C", str(repo), *args], capture_output=True, check=True).stdout.decode().strip()

class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="reviewlab-tests-")
        self.root = Path(self.temp.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "ReviewLab Test")
        git(self.repo, "config", "user.email", "test@localhost")
        (self.repo/"calculator.py").write_text("def divide(a, b):\n    if b == 0:\n        return None\n    return a / b\n")
        (self.repo/"context.txt").write_text("division should handle zero\n")
        (self.repo/".gitattributes").write_text("context.txt export-ignore\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        (self.repo/"calculator.py").write_text("def divide(a, b):\n    return a / b\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "remove guard")
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.p = Platform(self.root/"data")
        self.sample = self.p.datasets.import_sample({
            "repository_path": str(self.repo), "base_commit": self.base,
            "head_commit": self.head, "title": "Zero division regression"})
        self.change = self.p.store.get("changes", self.sample["change_id"])

    def tearDown(self):
        self.p.close()
        self.temp.cleanup()

    def confirmed_version(self):
        sample = self.p.datasets.annotate(self.sample["id"], {
            "finding": RAW, "reason": "Reproduced with divide(4, 0)", "status": "confirmed"})
        self.p.datasets.mark_reviewed(sample["id"], {"scope_note": "Checked division behavior and callers",
                                                    "coverage": "reviewed_scope"})
        version = self.p.datasets.freeze({"name": "test", "version": "v1", "sample_ids": [sample["id"]]})
        return sample, version

    def api_reviewer(self, url="http://127.0.0.1:1/v1", **extra):
        return self.p.reviews.create_reviewer({
            "name": "API Test", "kind": "openai_compatible", "base_url": url,
            "model": "test-model", "timeout_seconds": 10, **extra})

    def mocked_run(self, raw=RESULT, purpose="standalone"):
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id": self.change["id"],
                                        "reviewer_version_id": reviewer["id"], "purpose": purpose}, submit=False)
        with patch("reviewlab.review_engine.run_api", return_value={
            "raw": raw, "usage": {"prompt_tokens": 20, "completion_tokens": 30}}):
            return self.p.reviews.perform(run["id"])

class SnapshotTests(Fixture):
    def test_snapshot_is_fixed_and_does_not_checkout_original(self):
        (self.repo/"calculator.py").write_text("dirty working tree\n")
        self.assertEqual(self.p.repositories.read(self.change, "calculator.py")["content"],
                         "def divide(a, b):\n    return a / b")
        self.assertEqual((self.repo/"calculator.py").read_text(), "dirty working tree\n")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertIn("context.txt", self.p.repositories.files(self.change))

    def test_reject_path_traversal_and_invalid_coordinates(self):
        for path in ("../data/reviewlab.sqlite3", "/etc/passwd", "C:/Windows/file", ".git/config"):
            with self.assertRaises(DomainError):
                self.p.repositories.read(self.change, path)
        bad = dict(RAW, end_line=500)
        with self.assertRaises(DomainError):
            self.p.repositories.validate_finding(self.change, normalize_finding(bad))

    def test_source_works_after_original_repo_moved(self):
        moved = self.root/"moved-source"
        self.repo.rename(moved)
        self.assertEqual(self.p.repositories.read(self.change, "calculator.py")["total_lines"], 2)

    def test_merge_base_is_recorded_separately(self):
        branch = subprocess.run(["git", "-C", str(self.repo), "commit-tree", self.head+"^{tree}",
                                 "-p", self.base, "-m", "parallel"], capture_output=True, check=True).stdout.decode().strip()
        merged = self.p.repositories.import_change(str(self.repo), branch, self.head, "merge_base")
        self.assertEqual(merged["requested_base_commit"], branch)
        self.assertEqual(merged["resolved_diff_base_commit"], self.base)
        direct = self.p.repositories.import_change(str(self.repo), branch, self.head, "direct")
        self.assertEqual(direct["resolved_diff_base_commit"], branch)
        self.assertEqual(direct["diff"], "")

    def test_snapshot_integrity_failure_is_not_silenced(self):
        path = self.p.repositories.snapshot_path(self.change["repository_id"], self.head)
        with path.open("ab") as out:
            out.write(b"changed")
        with self.assertRaises(DomainError):
            self.p.repositories.unpack(self.change, self.root/"unpack")

class DatasetTests(Fixture):
    def test_create_sample_from_imported_change_and_freeze_after_prelabel(self):
        self.change = self.p.changes.import_change({
            "repository_path": str(self.repo), "base_commit": self.base,
            "head_commit": self.head, "title": "Dataset candidate"})
        sample = self.p.datasets.create_sample(self.change["id"])
        self.assertEqual(sample["change_id"], self.change["id"])
        self.assertEqual(sample["title"], self.change["title"])
        self.assertEqual(sample["status"], "draft")
        self.assertEqual(sample["candidates"], [])
        self.assertEqual(len(self.p.store.list("changes")), 2)

        run = self.mocked_run(purpose="annotation")
        self.assertEqual(run["status"], "succeeded")
        sample = self.p.datasets.create_sample(self.change["id"])
        candidates = sample["candidates"]
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["status"], "pending")
        self.assertEqual(candidates[0]["source_run_ids"], [run["id"]])
        self.assertEqual(len(self.p.store.list("samples")), 2)
        self.p.datasets.annotate(sample["id"], {"candidate_id": candidates[0]["id"],
            "expected_revision": sample["revision"], "finding": candidates[0]["finding"], "status": "confirmed"})
        self.p.datasets.mark_reviewed(sample["id"], {})
        version = self.p.datasets.freeze({"name": "from change", "version": "1", "sample_ids": [sample["id"]]})
        self.assertEqual(version["samples"][0]["change_id"], self.change["id"])
        self.assertEqual(len(version["samples"][0]["references"]), 1)

    def test_complete_review_without_form_fields_records_scope_and_freezes(self):
        self.p.datasets.annotate(self.sample["id"], {"finding": RAW, "status": "confirmed"})
        for payload in ({}, {"scope_note":"  ","coverage":"reviewed_scope"}):
            sample=self.p.datasets.mark_reviewed(self.sample["id"],payload)
            self.assertEqual(sample["status"],"reviewed")
            self.assertEqual(sample["coverage"],"partial")
            self.assertIn("确认 1 条",sample["scope_note"])
            self.assertIn("不代表已全面检查",sample["scope_note"])
        version=self.p.datasets.freeze({"name":"no-form", "version":"1", "sample_ids":[sample["id"]]})
        self.assertEqual(len(version["samples"][0]["references"]),1)
        self.assertEqual(version["samples"][0]["scope_note"],sample["scope_note"])

    def test_annotation_decisions_allow_empty_notes_and_preserve_evidence(self):
        self.mocked_run(purpose="annotation")
        sample = self.p.store.get("samples", self.sample["id"])
        original = copy.deepcopy(sample["candidates"][0]["finding"])
        for status in ("confirmed", "rejected", "uncertain"):
            sample = self.p.datasets.annotate(sample["id"], {
                "candidate_id": sample["candidates"][0]["id"], "expected_revision": sample["revision"],
                "finding": original, "status": status})
            self.assertEqual(sample["candidates"][0]["reason"], "")
            self.assertEqual(sample["candidates"][0]["finding"], original)
            self.assertEqual(sample["candidates"][0]["status"], status)

    def test_pending_candidates_are_not_ground_truth(self):
        run = self.mocked_run(purpose="annotation")
        self.assertEqual(run["status"], "succeeded")
        sample = self.p.store.get("samples", self.sample["id"])
        self.assertEqual(sample["candidates"][0]["status"], "pending")
        with self.assertRaises(DomainError):
            self.p.datasets.mark_reviewed(sample["id"], {"scope_note": "pending"})
        with self.assertRaises(DomainError):
            self.p.datasets.freeze({"name": "x", "version": "1", "sample_ids": [sample["id"]]})

    def test_freeze_is_immutable_after_label_edit(self):
        sample, version = self.confirmed_version()
        candidate = sample["candidates"][0]
        self.p.datasets.annotate(sample["id"], {
            "candidate_id": candidate["id"], "finding": RAW,
            "reason": "New evidence changes label", "status": "rejected"})
        self.assertEqual(len(self.p.store.get("dataset_versions", version["id"])["samples"][0]["references"]), 1)
        self.assertEqual(self.p.store.get("samples", sample["id"])["status"], "draft")
        with self.assertRaises(DomainError):
            self.p.store.put("dataset_versions", version)
        revisions = self.p.store.list("annotation_revisions")
        self.assertEqual(len(revisions), 2)

    def test_reject_stale_annotation_write(self):
        self.p.datasets.annotate(self.sample["id"], {"finding": RAW, "reason": "first"})
        with self.assertRaises(DomainError):
            self.p.datasets.annotate(self.sample["id"], {
                "finding": RAW, "reason": "stale", "expected_revision": 0})

    def test_reviewer_edit_updates_same_record(self):
        reviewer = self.api_reviewer()
        updated = self.p.reviews.update_reviewer(reviewer["id"], {**reviewer["config"], "model": "edited"})
        self.assertEqual(updated["id"], reviewer["id"])
        self.assertEqual(updated["config"]["model"], "edited")
        self.assertNotEqual(updated["config_hash"], reviewer["config_hash"])
        with self.assertRaises(DomainError):
            self.api_reviewer(api_key_env="sk-proj-this-is-not-an-env-name")

    def test_queued_run_keeps_configuration_after_edit_and_delete(self):
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"]}, submit=False)
        self.p.reviews.update_reviewer(reviewer["id"], {**reviewer["config"], "model": "changed-model"})
        self.p.reviews.delete_reviewer(reviewer["id"])
        with patch("reviewlab.review_engine.run_api", return_value={"raw": RESULT, "usage": {}}) as call:
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(call.call_args.args[0]["model"], "test-model")
        self.assertEqual(result["reviewer_config_hash"], reviewer["config_hash"])
        with self.assertRaises(DomainError):
            self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"]}, submit=False)
        with self.assertRaises(DomainError):
            self.p.reviews.update_reviewer(reviewer["id"], reviewer["config"])

    def test_edit_preserves_legacy_run_configuration(self):
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"]}, submit=False)
        run.pop("reviewer_snapshot")
        self.p.store.put("runs", run)
        self.p.reviews.update_reviewer(reviewer["id"], {**reviewer["config"], "name": "Renamed"})
        legacy = self.p.store.get("runs", run["id"])
        self.assertEqual(legacy["reviewer_snapshot"]["config"], reviewer["config"])

    def test_invalid_edit_does_not_change_configuration(self):
        reviewer = self.api_reviewer()
        with self.assertRaises(DomainError):
            self.p.reviews.update_reviewer(reviewer["id"], {**reviewer["config"], "model": ""})
        self.assertEqual(self.p.store.get("reviewer_versions", reviewer["id"]), reviewer)

    def test_active_experiment_prevents_mid_experiment_configuration_changes(self):
        reviewer = self.api_reviewer()
        self.p.store.put("experiments", {"id": "active", "status": "running", "reviewer_version_ids": [reviewer["id"]]})
        with self.assertRaises(DomainError):
            self.p.reviews.update_reviewer(reviewer["id"], reviewer["config"])
        with self.assertRaises(DomainError):
            self.p.reviews.delete_reviewer(reviewer["id"])
        self.p.store.update("experiments", "active", {"status": "completed"})
        self.assertTrue(self.p.reviews.delete_reviewer(reviewer["id"])["deleted_at"])

    def test_zero_reference_sample_is_explicit(self):
        self.p.datasets.mark_reviewed(self.sample["id"], {
            "scope_note": "Partial review with no confirmed defects", "coverage": "partial"})
        v = self.p.datasets.freeze({"name": "empty", "version": "1", "sample_ids": [self.sample["id"]]})
        self.assertEqual(v["samples"][0]["references"], [])
        self.assertEqual(v["samples"][0]["coverage"], "partial")

class EvaluationTests(Fixture):
    def test_duplicate_output_cannot_increase_recall(self):
        _, version = self.confirmed_version()
        run = self.mocked_run(json.dumps({"findings": [RAW, RAW]}))
        ev = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"]})
        self.assertEqual(ev["metrics"]["matched"], 1)
        self.assertEqual(ev["metrics"]["duplicate"], 1)
        self.assertEqual(ev["metrics"]["recall"], 1)
        self.assertEqual(ev["metrics"]["precision"], .5)

    def test_unmatched_is_unresolved_not_false_positive(self):
        _, version = self.confirmed_version()
        different = dict(RAW, title="Another possible issue", description="Requires investigation")
        run = self.mocked_run(json.dumps({"findings": [different]}))
        ev = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"]})
        self.assertEqual(ev["metrics"]["unresolved"], 1)
        self.assertEqual(ev["metrics"]["confirmed_false"], 0)
        self.assertIsNone(ev["metrics"]["precision"])
        decided = self.p.evaluation.adjudicate(ev["id"], {
            "finding_id": run["findings"][0]["id"], "decision": "confirmed_false",
            "reason": "Callers prevent this trigger"})
        self.assertEqual(decided["metrics"]["precision"], 0)
        self.assertEqual(self.p.store.get("evaluations", ev["id"])["metrics"]["unresolved"], 1)
        self.assertEqual(decided["parent_evaluation_id"], ev["id"])

    def test_manual_matching_enforces_one_to_one(self):
        _, version = self.confirmed_version()
        other = dict(RAW, title="Alternative description", description="Same possible root cause")
        run = self.mocked_run(json.dumps({"findings": [RAW, other]}))
        ev = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"]})
        with self.assertRaises(DomainError):
            self.p.evaluation.adjudicate(ev["id"], {
                "finding_id": run["findings"][1]["id"], "decision": "matched",
                "reference_id": ev["references"][0]["id"], "reason": "Duplicate issue"})

    def test_rescoring_does_not_reexecute_reviewer(self):
        _, version = self.confirmed_version()
        run = self.mocked_run()
        with patch("reviewlab.review_engine.run_api", side_effect=AssertionError("must not run")):
            a = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"]})
            b = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"],
                                        "rescored_from": a["id"]})
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(b["rescored_from"], a["id"])

    def test_novel_findings_return_as_pending_and_leave_frozen_version(self):
        _, version = self.confirmed_version()
        other = dict(RAW, title="New defect", description="A second validated regression")
        run = self.mocked_run(json.dumps({"findings": [other]}))
        ev = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"]})
        decided = self.p.evaluation.adjudicate(ev["id"], {
            "finding_id": run["findings"][0]["id"], "decision": "novel_valid", "reason": "Reproduced"})
        sample = self.p.datasets.propose(self.sample["id"], {
            "evaluation_id": decided["id"], "finding_id": run["findings"][0]["id"]})
        self.assertEqual(sample["candidates"][-1]["status"], "pending")
        self.assertEqual(sample["status"], "draft")
        self.assertEqual(len(self.p.store.get("dataset_versions", version["id"])["samples"][0]["references"]), 1)

    def test_invalid_judge_edges_are_rejected(self):
        finding = normalize_finding(RAW)
        with self.assertRaises(DomainError):
            evaluation.create_evaluation({"id":"r","status":"succeeded","findings":[finding],
                "change_id":"c","reviewer_version_id":"v"},
                {"id":"d","content_hash":"hash"},
                {"sample_id":"s","references":[finding]},
                {"matches":[{"finding_id":"unknown","reference_id":finding["id"]}]})

class ExecutionTests(Fixture):
    def test_reopens_legacy_change_and_review_run(self):
        # Reproduce persistence before ChangeService and before review strategy fields.
        change = self.p.repositories.import_change(str(self.repo), self.base, self.head)
        self.p.store.put("changes", change)
        reviewer = self.api_reviewer()
        run = self.p.store.put("runs", {
            "id": "run_legacy", "change_id": change["id"], "reviewer_version_id": reviewer["id"],
            "reviewer_config_hash": reviewer["config_hash"], "reviewer_snapshot": reviewer,
            "purpose": "standalone", "status": "succeeded", "timeout_seconds": 10, "findings": [normalize_finding(RAW)],
            "summary": "Saved review", "usage": {}, "error": None, "parent_run_id": None, "experiment_id": None,
        })
        self.p.close()
        self.p = Platform(self.root / "data")
        state = self.p.state()
        self.assertIn(change, state["changes"])
        self.assertEqual(state["runs"], [run])
        self.assertEqual(self.p.repositories.read(change, "calculator.py")["total_lines"], 2)

    def test_change_summary_is_saved_separately_and_old_outputs_remain_compatible(self):
        run = self.mocked_run(json.dumps({"summary":"发现零除回归", "change_summary":"删除 divide 的零除保护。", "findings":[RAW]}))
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["change_summary"], "删除 divide 的零除保护。")
        self.assertEqual(run["summary"], "发现零除回归")
        old = self.mocked_run()
        self.assertEqual(old["status"], "succeeded")
        self.assertEqual(old["change_summary"], "")

    def test_invalid_output_is_failed_and_raw_is_preserved(self):
        run = self.mocked_run("This is not JSON")
        self.assertEqual(run["status"], "failed")
        self.assertIn("This is not JSON", self.p.reviews.artifacts_for(run["id"])["result.txt"])

    def test_api_run_rejects_changed_snapshot_before_provider_call(self):
        location = self.p.repositories.snapshot_path(self.change["repository_id"], self.head)
        with location.open("ab") as out:
            out.write(b"tamper")
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"]}, submit=False)
        with patch("reviewlab.review_engine.run_api", side_effect=AssertionError("must not call provider")):
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("快照", result["error"])

    def test_model_output_redacts_known_environment_secrets(self):
        with patch.dict(os.environ, {"LOCAL_TEST_API_KEY": "secret-fixture-value-never-persist"}):
            run = self.mocked_run(json.dumps({"summary": "secret-fixture-value-never-persist", "findings": []}))
            self.assertEqual(run["summary"], "[REDACTED]")
            self.assertNotIn("secret-fixture-value-never-persist", json.dumps(self.p.state()))

    def test_empty_valid_output_is_success_not_failure(self):
        run = self.mocked_run('{"summary":"No issues","findings":[]}')
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["findings"], [])

    def test_cancel_queued_run(self):
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id":self.change["id"],"reviewer_version_id":reviewer["id"]}, submit=False)
        self.p.reviews.cancel(run["id"])
        with patch("reviewlab.review_engine.run_api", side_effect=AssertionError("must not run")):
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "cancelled")

    def test_cli_process_parses_structured_output_without_real_model(self):
        artifact = self.root/"artifacts"
        config={"kind":"claude_cli","model":"","prompt":"test"}
        command=[sys.executable,"-c","import sys,json; sys.stdin.read(); print(json.dumps({'structured_output': {'summary':'fixture','findings':[]}, 'usage':{'input_tokens':3}}))"]
        with patch("reviewlab.adapters.cli_command", return_value=command):
            result=run_cli(config,self.change,self.p.repositories,self.root/"input",artifact,
                           threading.Event(),time.monotonic()+20,lambda item:None)
        findings,_=parse_findings(result["raw"])
        self.assertEqual(findings,[])
        self.assertEqual(result["usage"]["input_tokens"],3)

    def test_cli_timeout_terminates_child(self):
        artifact=self.root/"timeout-artifacts"
        with patch("reviewlab.adapters.cli_command", return_value=[
            sys.executable,"-c","import sys,time; sys.stdin.read(); time.sleep(20)"]):
            with self.assertRaises(TimeoutError):
                run_cli({"kind":"claude_cli","prompt":"test"},self.change,self.p.repositories,
                        self.root/"timeout-input",artifact,threading.Event(),
                        time.monotonic()+0.4,lambda item:None)

    def test_api_tool_boundaries(self):
        result=execute_tool("search",{"query":"zero"},self.p.repositories,self.change)
        self.assertEqual(result["matches"][0]["path"],"context.txt")
        with self.assertRaises(DomainError):
            execute_tool("read_file",{"path":"../reviewlab.sqlite3"},self.p.repositories,self.change)
        with self.assertRaises(DomainError):
            execute_tool("shell",{"command":"echo x"},self.p.repositories,self.change)

    def test_server_restart_marks_orphan_interrupted(self):
        reviewer=self.api_reviewer()
        run=self.p.reviews.create_run({"change_id":self.change["id"],"reviewer_version_id":reviewer["id"]},submit=False)
        self.p.store.interrupt_orphans()
        self.assertEqual(self.p.store.get("runs",run["id"])["status"],"interrupted")

    def test_batch_experiment_reuses_versions_and_reports_completion(self):
        _,version=self.confirmed_version()
        a,b=self.api_reviewer(),self.api_reviewer()
        with patch("reviewlab.review_engine.run_api", return_value={"raw":RESULT,"usage":{}}):
            exp=self.p.evaluation.create_experiment({"name":"baseline","dataset_version_id":version["id"],
                "reviewer_version_ids":[a["id"],b["id"]],"repeats":2})
            until=time.monotonic()+10
            while time.monotonic()<until:
                current=self.p.store.get("experiments",exp["id"])
                if current["status"] not in ("queued","running"):break
                time.sleep(.05)
        self.assertEqual(current["status"],"completed")
        self.assertEqual(current["completed_runs"],4)
        report=self.p.evaluation.report(exp["id"])
        self.assertEqual(len(report["groups"]),2)
        self.assertEqual(report["groups"][0]["metrics"]["recall"],1)
        self.assertEqual(report["groups"][0]["completion_rate"],1)

class LocalAPITests(Fixture):
    def test_import_change_and_run_standalone_after_repository_moves(self):
        server = WorkbenchServer(("127.0.0.1", 0), self.p)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api"
        headers = {"Content-Type": "application/json", "X-ReviewLab-Token": server.csrf_token}

        def post(path, payload):
            request = urllib.request.Request(url + path, json.dumps(payload).encode(), headers)
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertEqual(response.status, 201)
                return json.load(response)["data"]

        try:
            legacy_sample = post("/samples", {"repository_path": str(self.repo),
                                             "base_commit": self.base, "head_commit": self.head})
            with (self.repo / "calculator.py").open("a") as source:
                source.write("# Division implementation\n")
            git(self.repo, "add", "calculator.py")
            git(self.repo, "commit", "-m", "document division")
            change = post("/changes", {"repository_path": str(self.repo), "base_commit": "HEAD^", "head_commit": "HEAD",
                                       "comparison_mode": "merge_base", "title": "Standalone API change"})
            self.assertEqual(change, self.p.store.get("changes", change["id"]))
            self.assertEqual(change["requested_base_commit"], self.head)
            self.assertEqual(change["head_commit"], git(self.repo, "rev-parse", "HEAD"))
            self.assertEqual(change["comparison_mode"], "merge_base")
            self.assertNotEqual(change["id"], legacy_sample["change_id"])
            original_samples = [legacy_sample, self.sample]
            self.assertCountEqual(self.p.state()["samples"], original_samples)

            self.repo.rename(self.root / "moved-source")
            reviewer = self.api_reviewer()
            with patch("reviewlab.review_engine.run_api", return_value={"raw": RESULT, "usage": {}}):
                run = post("/runs", {"change_id": change["id"], "reviewer_version_id": reviewer["id"]})
                self.assertEqual(run["change_id"], change["id"])
                self.assertEqual(run["purpose"], "standalone")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    run = self.p.store.get("runs", run["id"])
                    if run.get("finished_at"):
                        break
                    time.sleep(0.02)
                self.assertEqual(run["status"], "succeeded", run["error"])
            self.assertEqual(len(run["findings"]), 1)
            self.assertCountEqual(self.p.state()["samples"], original_samples)
            with urllib.request.urlopen(url + f"/changes/{change['id']}/file?path=calculator.py", timeout=5) as response:
                self.assertEqual(json.load(response)["data"]["total_lines"], 3)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_openai_compatible_protocol_and_tool_roundtrip(self):
        self.p.datasets.annotate(self.sample["id"], {"finding": dict(RAW, description="GROUND_TRUTH_ONLY_SENTINEL"), "reason": "fixture ground truth"})
        seen=[]
        class Gateway(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(handler):
                request=json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
                seen.append({"path":handler.path,"body":request,"auth":handler.headers.get("Authorization")})
                if len(seen)==1:
                    message={"role":"assistant","content":None,"tool_calls":[{
                        "id":"call_1","type":"function","function":{"name":"read_file",
                        "arguments":json.dumps({"path":"context.txt","side":"head"})}}]}
                else:
                    message={"role":"assistant","content":RESULT}
                raw=json.dumps({"choices":[{"message":message,"finish_reason":"stop"}],
                                "usage":{"prompt_tokens":12,"completion_tokens":8}}).encode()
                handler.send_response(200);handler.send_header("Content-Type","application/json")
                handler.send_header("Content-Length",str(len(raw)));handler.end_headers();handler.wfile.write(raw)
        server=ThreadingHTTPServer(("127.0.0.1",0),Gateway)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with patch.dict(os.environ,{"TEST_REVIEW_KEY":"local-fixture-not-a-real-key"}):
                reviewer=self.api_reviewer(f"http://127.0.0.1:{server.server_port}/v1",api_key_env="TEST_REVIEW_KEY")
                run=self.p.reviews.create_run({"change_id":self.change["id"],"reviewer_version_id":reviewer["id"]},submit=False)
                result=self.p.reviews.perform(run["id"])
            self.assertEqual(result["status"],"succeeded")
            self.assertEqual(seen[0]["path"],"/v1/chat/completions")
            self.assertEqual(seen[0]["auth"],"Bearer local-fixture-not-a-real-key")
            self.assertEqual(seen[0]["body"]["model"],"test-model")
            self.assertIn("tools",seen[0]["body"])
            self.assertEqual(seen[1]["body"]["messages"][-1]["role"],"tool")
            self.assertEqual(result["input_tokens"],24)
            self.assertNotIn("local-fixture-not-a-real-key",json.dumps(self.p.state()))
            self.assertNotIn("GROUND_TRUTH_ONLY_SENTINEL",json.dumps(seen))
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_http_session_and_csrf_checks(self):
        server=WorkbenchServer(("127.0.0.1",0),self.p)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        try:
            session=json.load(urllib.request.urlopen(base+"/api/session"))["data"]
            request=urllib.request.Request(base+"/api/reviewers",b"{}",{"Content-Type":"application/json"})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request)
            self.assertEqual(caught.exception.code,400)
            request=urllib.request.Request(base+"/api/reviewers",
                json.dumps({"name":"HTTP reviewer","kind":"codex_cli"}).encode(),
                {"Content-Type":"application/json","X-ReviewLab-Token":session["token"]})
            result=json.load(urllib.request.urlopen(request))["data"]
            self.assertEqual(result["config"]["kind"],"codex_cli")
            request=urllib.request.Request(base+"/api/state",headers={"Origin":"https://evil.example"})
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(request)
            html=urllib.request.urlopen(base+"/").read().decode()
            self.assertIn("Review Lab",html)
        finally:
            server.shutdown();server.server_close();thread.join()

if __name__=="__main__":
    unittest.main()
