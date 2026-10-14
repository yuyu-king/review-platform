import copy
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_platform import Fixture, RAW
from reviewlab.domain import DomainError
from reviewlab.index_query import query_index
from reviewlab.java_context import JavaContext
from reviewlab.project_knowledge import ProjectKnowledge
from reviewlab.verification_worker import VerificationWorker
from reviewlab.experiment_report import compare_groups


class ExtensionTests(Fixture):
    def test_knowledge_requires_confirmation_filters_paths_and_freezes(self):
        knowledge = ProjectKnowledge(self.p.store)
        payload = {"name": "Division contract", "repository_id": self.change["repository_id"],
                   "entries": [{"path_glob": "*.py", "content": "Zero divisor returns None", "source": "API contract"},
                               {"path_glob": "*.java", "content": "Other module", "source": "Specification"}]}
        with self.assertRaises(DomainError):
            knowledge.create(payload)
        version = knowledge.create({**payload, "confirmed": True})
        selected = knowledge.select(version["id"], self.change)
        self.assertEqual(len(selected["entries"]), 1)
        with self.assertRaises(DomainError):
            knowledge.select(version["id"], {**self.change, "repository_id": "other"})
        reviewer = self.p.reviews.create_reviewer({"name": "CLI", "kind": "claude_cli"})
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"],
            "strategy_id": "deep-v1", "knowledge_version_id": version["id"]}, submit=False)
        self.assertEqual(run["knowledge_snapshot"]["entries"], selected["entries"])
        _, dataset = self.confirmed_version()
        with patch.object(self.p.reviews.pool, "submit"):
            experiment = self.p.evaluation.create_experiment({"name": "Knowledge ablation", "dataset_version_id": dataset["id"],
                "reviewer_version_ids": [reviewer["id"]], "strategy_ids": ["deep-v1"], "knowledge_version_ids": [version["id"]]})
        self.assertEqual(len(experiment["variants"]), 2)
        self.assertEqual(experiment["total_runs"], 6)
        report = self.p.evaluation.report(experiment["id"])
        self.assertEqual(report["comparisons"][0]["baseline_variant_id"], reviewer["id"]+":deep-v1")

    def test_benchmark_import_is_pending_idempotent_and_split_guarded(self):
        case = {"case_id": "zero", "repository_path": str(self.repo), "base_commit": self.base,
                "head_commit": self.head, "proposed_references": [RAW],
                "benchmark": {"root_cause_group": "zero", "role": "defect", "split": "holdout"}}
        manifest = {"schema_version": 1, "cases": [case]}
        imported = self.p.datasets.import_benchmark(manifest)
        self.assertEqual(imported, self.p.datasets.import_benchmark(manifest))
        sample = self.p.store.get("samples", imported["sample_ids"][0])
        self.assertEqual(sample["candidates"][0]["status"], "pending")
        self.assertEqual(sample["status"], "draft")
        bad = copy.deepcopy(case)
        bad["benchmark"]["split"] = "development"
        with self.assertRaisesRegex(DomainError, "同根因"):
            self.p.datasets.import_benchmark({"schema_version": 1, "cases": [case, bad]})
        self.p.datasets.annotate(sample["id"], {"candidate_id": sample["candidates"][0]["id"], "finding": RAW, "status": "confirmed"})
        self.p.datasets.mark_reviewed(sample["id"], {})
        with self.assertRaisesRegex(DomainError, "数据划分"):
            self.p.datasets.freeze({"name": "bench", "version": "1", "sample_ids": [sample["id"]], "split": "development"})
        version = self.p.datasets.freeze({"name": "bench", "version": "1", "sample_ids": [sample["id"]], "split": "holdout"})
        self.assertEqual(version["samples"][0]["benchmark"]["human_review_status"], "reviewed")

    def test_missing_indexer_is_explicit_fallback(self):
        index = JavaContext(self.root, self.p.repositories)
        index.jar = self.root / "missing.jar"
        result = index.build(self.change, threading.Event(), 0)
        self.assertEqual(result["status"], "unavailable")
        self.assertTrue(result["limitations"])

    def test_verification_disabled_without_pinned_image(self):
        with patch.dict(os.environ, {"REVIEWLAB_VERIFICATION_IMAGE": "image:latest"}), patch("reviewlab.verification_worker.subprocess.run") as execute:
            self.assertFalse(self.p.verification.availability()["ready"])
            with self.assertRaises(DomainError):
                self.p.verification.create("missing", "missing")
            execute.assert_not_called()

    def test_verification_observations_and_incomplete_builds(self):
        reviewer = self.p.reviews.create_reviewer({"name": "CLI", "kind": "claude_cli"})
        for base_status, head_status, expected in (("healthy", "defect", "observed_regression"),
                ("incomplete", "defect", "incomplete"), ("defect", "defect", "inconclusive"),
                ("defect", "healthy", "inconclusive")):
            run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"]}, submit=False)
            self.p.store.update("runs", run["id"], {"status": "succeeded", "findings": [{**RAW, "id": "f1"}]})
            def generate(config, change, repos, workspace, *args):
                repos.unpack(change, workspace)
                return {"raw": json.dumps({"source": "public class ReviewLabProbe {}", "reason": "Probe"}), "usage": {}}
            class Process:
                returncode = 0
                def poll(self): return 0
                def wait(self, **kwargs): return 0
            def launch(command, **kwargs):
                side = "base" if command[command.index("--name")+1].endswith("-base") else "head"
                kwargs["stdout"].write(json.dumps({"status": base_status if side == "base" else head_status}).encode())
                kwargs["stdout"].flush()
                return Process()
            with patch.object(self.p.verification, "availability", return_value={"ready": True, "image": "test@sha256:"+"a"*64}), \
                 patch.object(self.p.verification.pool, "submit"), \
                 patch("reviewlab.verification_worker.run_cli", side_effect=generate), \
                 patch("reviewlab.verification_worker.subprocess.Popen", side_effect=launch), \
                 patch("reviewlab.verification_worker.subprocess.run"):
                record = self.p.verification.create(run["id"], "f1")
                self.p.verification.perform(record["id"])
            actual = self.p.store.get("verifications", record["id"])
            self.assertEqual(actual["status"], expected, actual)
            self.assertEqual(self.p.store.get("runs", run["id"])["findings"], [{**RAW, "id": "f1"}])


class IndexTests(unittest.TestCase):
    def test_report_tracks_gains_losses_and_rejected_true_candidates(self):
        old = {**RAW, "id": "old"}
        new = {**RAW, "id": "new", "title": "Second cause", "description": "Other consequence"}
        refs = [old, new]
        def group(strategy, hit):
            run = {"id": strategy, "change_id": "c", "repeat_index": 1, "duration_seconds": 10,
                   "candidate_findings": [{**old, "candidate_id": "candidate-old"}],
                   "verification_verdicts": [{"candidate_id": "candidate-old", "decision": "refuted"}]}
            ev = {"review_run_id": strategy, "references": refs, "rows": [{"decision": "matched", "reference_id": hit}],
                  "metrics": {"confirmed_false": 0, "unresolved": 1}}
            return {"strategy_id": strategy, "reviewer_version_id": "r", "variant_id": strategy, "runs": [run], "evaluations": [ev]}
        comparison = compare_groups([group("baseline-v1", "old"), group("deep-v1", "new")])[0]
        row = comparison["rows"][0]
        self.assertEqual(row["gained_reference_ids"], ["new"])
        self.assertEqual(row["lost_reference_ids"], ["old"])
        self.assertEqual(row["new_severe_misses"], ["old"])
        self.assertEqual(row["possible_verifier_losses"][0]["reference_id"], "old")
        self.assertEqual(row["unresolved"], 1)

    def test_unresolved_edges_cannot_be_queried_as_missing_symbol(self):
        index = {"sides": {"head": {"edges": [{"target_id": None, "status": "unresolved"}]}}}
        for operation in ("incoming", "outgoing", "tests"):
            with self.assertRaises(ValueError):
                query_index(index, "head", operation)

    def test_container_command_has_restricted_mounts_and_resources(self):
        command = VerificationWorker.command("pinned-image", Path("source"), Path("runner"), "test")
        for flag, value in (("--network", "none"), ("--cap-drop", "ALL"), ("--memory", "512m"), ("--user", "65534:65534")):
            self.assertEqual(command[command.index(flag)+1], value)
        self.assertIn("--read-only", command)
        mounts = [command[i+1] for i, token in enumerate(command) if token == "--mount"]
        self.assertEqual(len(mounts), 2)
        self.assertTrue(all(m.endswith(",readonly") for m in mounts))

    def test_java_overloads_on_same_line_have_distinct_ids(self):
        jar = Path(__file__).resolve().parents[1]/"java-indexer/target/reviewlab-java-indexer.jar"
        if not jar.is_file():
            self.skipTest("Build the optional Java indexer to run its integration test")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"A.java").write_text("class A { int f(int x){return x;} int f(String x){return x.length();} int g(){return f(1);} void broken(){Missing.foo();} }", encoding="utf-8")
            output = root/"index.json"
            subprocess.run(["java", "-jar", str(jar), str(root), str(output)], check=True, capture_output=True, timeout=30)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len({s["id"] for s in data["symbols"]}), len(data["symbols"]))
            f = next(s for s in data["symbols"] if s["signature"] == "A.f(int)")
            calls = query_index({"sides": {"head": data}}, "head", "incoming", symbol_id=f["id"])
            self.assertEqual(len(calls["items"]), 1)
            self.assertGreater(calls["unresolved_count"], 0)
