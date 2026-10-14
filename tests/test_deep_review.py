import copy
import json
import sys
import time
from unittest.mock import patch
from tests.test_platform import Fixture, RAW
from reviewlab.domain import DomainError
from reviewlab.strategies import validate_stage


def stage_outputs():
    candidate = {**copy.deepcopy(RAW), "candidate_id": "c1", "root_cause": "Removed zero guard",
                 "trigger": "divide(4, 0)", "impact": "raises instead of returning None",
                 "change_relation": "Base guards zero; Head removed the guard"}
    return {
        "understand": {"change_summary": "移除零除数保护", "tasks": [
            {"task_id": "t1", "paths": ["calculator.py"], "risk": "Zero division"}], "coverage_limits": []},
        "discover": {"candidates": [candidate], "task_results": [
            {"task_id": "t1", "status": "checked", "reason": "Compared caller and zero guard"}], "coverage_limits": []},
        "verify": {"verdicts": [{"candidate_id": "c1", "decision": "supported",
            "reason": "Base guards zero; Head divides directly", "evidence": [
                {"path": "calculator.py", "side": "head", "start_line": 2, "reason": "Direct division"}]}], "coverage_limits": []},
        "consolidate": {"summary": "发现零除数回归", "groups": [
            {"primary_id": "c1", "candidate_ids": ["c1"], "reason": "Independent root cause"}], "coverage_limits": []}
    }


class DeepReviewTests(Fixture):
    def test_larger_total_budget_extends_every_stage_and_retry_preserves_it(self):
        reviewer = self.p.reviews.create_reviewer({"name": "Long review", "kind": "claude_cli"})
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"],
            "strategy_id": "deep-v1", "timeout_seconds": 2400}, submit=False)
        durations = []
        outputs = stage_outputs()
        def fake(config, change, repo, workspace, artifact, event, deadline, emit):
            durations.append(deadline-time.monotonic())
            return {"raw": json.dumps(outputs[artifact.name]), "usage": {}}
        with patch("reviewlab.strategies.run_cli", side_effect=fake):
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "succeeded", result.get("error"))
        for actual, expected in zip(durations, (240, 1200, 720, 240)):
            self.assertAlmostEqual(actual, expected, delta=3)
        with patch.object(self.p.reviews.pool, "submit"):
            retried = self.p.reviews.retry(run["id"])
        self.assertEqual(retried["timeout_seconds"], 2400)

    def create(self, kind="claude_cli"):
        reviewer = self.p.reviews.create_reviewer({"name": "CLI Test", "kind": kind})
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"],
                                         "strategy_id": "deep-v1"}, submit=False)
        return reviewer, run

    def execute(self, outputs, failure=None):
        reviewer, run = self.create()
        def fake(config, change, repo, workspace, artifact, event, deadline, emit):
            key = artifact.name
            self.assertNotIn("reference_answers", config["_task_prompt"])
            self.assertEqual(config["_output_schema"], run["strategy_snapshot"]["stages"][["understand", "discover", "verify", "consolidate"].index(key)]["schema"])
            if key == failure:
                raise TimeoutError()
            return {"raw": json.dumps(outputs[key]), "usage": {"input_tokens": 10, "output_tokens": 2}}
        with patch("reviewlab.strategies.run_cli", side_effect=fake):
            return self.p.reviews.perform(run["id"])

    def test_deep_pipeline_preserves_evidence_and_frozen_strategy(self):
        run = self.execute(stage_outputs())
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual(run["timeout_seconds"], 1200)
        self.assertEqual(len(run["stages"]), 4)
        self.assertEqual(run["input_tokens"], 40)
        self.assertEqual(run["findings"][0]["verification_status"], "source_supported")
        self.assertEqual(run["findings"][0]["candidate_ids"], ["c1"])
        self.assertEqual(len(run["findings"][0]["evidence"]), 2)
        self.assertIn("尚未执行", run["coverage_limits"][-1])

    def test_insufficient_and_refuted_candidates_are_kept_out_of_final_findings(self):
        for decision in ("refuted", "insufficient"):
            outputs = stage_outputs()
            outputs["verify"]["verdicts"][0]["decision"] = decision
            outputs["consolidate"]["groups"] = []
            run = self.execute(outputs)
            self.assertEqual(run["status"], "succeeded", run["error"])
            self.assertEqual(run["findings"], [])
            self.assertEqual(len(run["candidate_findings"]), 1)
            self.assertEqual(run["verification_verdicts"][0]["decision"], decision)

    def test_timeout_preserves_candidates_and_marks_incomplete(self):
        run = self.execute(stage_outputs(), "verify")
        self.assertEqual(run["status"], "timed_out")
        self.assertEqual(run["stages"][-1]["status"], "incomplete")
        self.assertEqual(len(run["candidate_findings"]), 1)
        self.assertEqual(run["findings"], [])
        self.assertTrue(run["coverage_limits"])
        self.assertEqual(run["input_tokens"], 20)
        self.assertIsNone(run.get("cost_usd"))

    def test_missing_coverage_and_verdicts_and_invented_findings_fail_closed(self):
        changes = [("understand", "tasks", []), ("discover", "task_results", []),
                   ("verify", "verdicts", []), ("consolidate", "groups", [])]
        for stage, key, value in changes:
            outputs = stage_outputs()
            outputs[stage][key] = value
            run = self.execute(outputs)
            self.assertEqual(run["status"], "failed", stage)
            self.assertEqual(run["stages"][-1]["id"], stage)

    def test_invalid_evidence_and_unsupported_schema_are_rejected(self):
        outputs = stage_outputs()
        outputs["verify"]["verdicts"][0]["evidence"][0]["path"] = "../reference_answers.json"
        self.assertEqual(self.execute(outputs)["status"], "failed")
        outputs = stage_outputs()
        outputs["verify"]["verdicts"][0]["evidence"] = []
        self.assertEqual(self.execute(outputs)["status"], "failed")

    def test_api_deep_is_rejected_before_queueing(self):
        reviewer = self.api_reviewer()
        count = len(self.p.store.list("runs"))
        with self.assertRaisesRegex(DomainError, "CLI"):
            self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"], "strategy_id": "deep-v1"})
        self.assertEqual(len(self.p.store.list("runs")), count)

    def test_subprocess_four_stages_have_separate_workspaces_and_schemas(self):
        reviewer, run = self.create()
        outputs = stage_outputs()
        workspaces = []
        def command(config, workspace, artifact):
            workspaces.append(str(workspace))
            self.assertFalse((workspace / "reference_answers.json").exists())
            script = "import sys,json; from pathlib import Path; prompt=sys.stdin.read(); assert 'stage_input' in prompt; Path(sys.argv[2]).write_text(json.dumps({'ok':True,'tool':'snapshot_read','returned_lines':2})+'\\n'); print(json.dumps({'structured_output':json.loads(sys.argv[1]),'usage':{'input_tokens':5}}))"
            return [sys.executable, "-c", script, json.dumps(outputs[artifact.name]), str(artifact/"snapshot-tools.jsonl")]
        with patch("reviewlab.adapters.cli_command", side_effect=command):
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "succeeded", result["error"])
        self.assertEqual(len(set(workspaces)), 4)
        self.assertEqual(result["input_tokens"], 20)
        artifacts = self.p.reviews.artifacts_for(run["id"])
        self.assertIn("stages/verify/stdout.log", artifacts)

    def test_retry_keeps_original_configuration_after_edit(self):
        reviewer, run = self.create()
        self.p.reviews.update_reviewer(reviewer["id"], {**reviewer["config"], "model": "changed"})
        with patch.object(self.p.reviews.pool, "submit"):
            retried = self.p.reviews.retry(run["id"])
        self.assertEqual(retried["reviewer_config_hash"], run["reviewer_config_hash"])
        self.assertEqual(retried["strategy_config_hash"], run["strategy_config_hash"])

    def test_deep_cli_without_source_reads_fails_closed(self):
        _, run = self.create()
        script = "import sys,json; sys.stdin.read(); print(json.dumps({'structured_output':json.loads(sys.argv[1])}))"
        with patch("reviewlab.adapters.cli_command", return_value=[sys.executable, "-c", script,
                json.dumps(stage_outputs()["understand"])]):
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("未通过快照工具读取源码", result["error"])

    def test_experiment_snapshots_strategy_matrix_and_equal_budget(self):
        _, version = self.confirmed_version()
        reviewer, _ = self.create()
        with patch.object(self.p.reviews.pool, "submit"):
            exp = self.p.evaluation.create_experiment({"name": "strategy comparison", "dataset_version_id": version["id"],
                "reviewer_version_ids": [reviewer["id"]], "strategy_ids": ["baseline-v1", "deep-v1"]})
        self.assertEqual(exp["total_runs"], 6)
        self.assertEqual(exp["timeout_seconds"], 1200)
        self.assertEqual(len(exp["variants"]), 2)
        report = self.p.evaluation.report(exp["id"])
        self.assertEqual(len(report["groups"]), 2)
        self.assertIsNone(report["groups"][0]["metrics"]["recall"])

    def test_miss_diagnosis_creates_revision_and_cannot_diagnose_a_hit(self):
        _, version = self.confirmed_version()
        run = self.mocked_run(json.dumps({"summary": "", "findings": []}))
        ev = self.p.evaluation.score({"review_run_id": run["id"], "dataset_version_id": version["id"]})
        update = self.p.evaluation.diagnose_miss(ev["id"], {"reference_id": ev["references"][0]["id"],
            "cause": "unknown", "reason": "No candidate; insufficient trace to conclude why"})
        self.assertEqual(update["parent_evaluation_id"], ev["id"])
        self.assertNotIn("miss_diagnostics", self.p.store.get("evaluations", ev["id"]))
