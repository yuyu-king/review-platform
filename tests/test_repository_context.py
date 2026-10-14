import json
import unittest
from unittest.mock import patch
from tests.test_platform import Fixture, git
from reviewlab.adapters import execute_tool, task_prompt
from reviewlab.repository_context import collect_context, document_catalog, list_documents, prompt_context
from reviewlab.snapshot_mcp import SnapshotTools
from tests.test_deep_review import stage_outputs


class RepositoryContextTests(Fixture):
    def documented_change(self):
        documents = {
            "AGENTS.MD": "Base contract: orders must preserve inventory.\n",
            "README.md": "Project overview. [Rules](design/rules.md)\n",
            "design/rules.md": "Cancellation releases reserved inventory.\n",
            "src/orders/AGENTS.md": "Order module: operations are idempotent.\n",
            "src/payments/AGENTS.md": "UNRELATED_MODULE_INSTRUCTION\n",
            "src/orders/Handler.java": "class Handler { int value = 1; }\n",
            "docs/wiki/Home.md": "[Requirements](requirements.md)\n",
            "docs/wiki/requirements.md": "Base wiki requirement.\n",
            "docs/test-cases/answers.md": "EVALUATOR_ONLY_ANSWER\n",
        }
        for path, content in documents.items():
            target = self.repo/path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "Project contracts")
        base = git(self.repo, "rev-parse", "HEAD")
        (self.repo/"AGENTS.MD").write_text("Head contract: cancellation must release inventory.\n", encoding="utf-8")
        (self.repo/"docs/wiki/requirements.md").write_text("Head wiki requirement.\n", encoding="utf-8")
        (self.repo/"src/orders/Handler.java").write_text("class Handler { int value = 2; }\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "Change order behavior")
        sample = self.p.datasets.import_sample({"repository_path": str(self.repo), "base_commit": base,
                                                "head_commit": git(self.repo, "rev-parse", "HEAD")})
        return self.p.store.get("changes", sample["change_id"])

    def test_scoped_agents_wiki_links_and_snapshot_versions_are_loaded(self):
        change = self.documented_change()
        context = collect_context(self.p.repositories, change)
        head = {d["path"]: d for d in context["sides"]["head"]["documents"]}
        base = {d["path"]: d for d in context["sides"]["base"]["documents"]}
        self.assertIn("src/orders/AGENTS.md", head)
        self.assertNotIn("src/payments/AGENTS.md", head)
        self.assertIn("design/rules.md", head)
        self.assertIn("docs/wiki/requirements.md", head)
        self.assertIn("Head contract", head["AGENTS.MD"]["content"])
        self.assertIn("Base contract", base["AGENTS.MD"]["content"])
        self.assertNotIn("EVALUATOR_ONLY_ANSWER", json.dumps(context))
        self.assertEqual(context["content_hash"], collect_context(self.p.repositories, change)["content_hash"])

    def test_review_automatically_receives_docs_without_manual_knowledge(self):
        change = self.documented_change()
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id": change["id"], "reviewer_version_id": reviewer["id"]}, submit=False)
        (self.repo/"AGENTS.MD").write_text("FUTURE_WORKTREE_ANSWER", encoding="utf-8")
        captured = []
        def review(config, change, *args):
            captured.append(task_prompt(change, config))
            return {"raw": json.dumps({"summary": "fixture", "findings": []}), "usage": {}}
        with patch("reviewlab.review_engine.run_api", side_effect=review):
            result = self.p.reviews.perform(run["id"])
        self.assertEqual(result["status"], "succeeded", result.get("error"))
        self.assertIsNone(result["knowledge_snapshot"])
        self.assertEqual(result["repository_context"]["source_kind"], "repository_snapshots")
        self.assertIn("Head contract", captured[0])
        self.assertIn("Base wiki requirement", captured[0])
        self.assertNotIn("FUTURE_WORKTREE_ANSWER", captured[0])
        self.assertNotIn("EVALUATOR_ONLY_ANSWER", captured[0])

    def test_both_tools_page_the_frozen_document_catalog(self):
        change = self.documented_change()
        context = collect_context(self.p.repositories, change)
        workspace = self.root/"context-input"
        self.p.repositories.unpack(change, workspace)
        (workspace/"project-context.json").write_text(json.dumps(context), encoding="utf-8")
        server = SnapshotTools(workspace)
        first = server.call("snapshot_project_docs", {"side": "head", "limit": 1})
        self.assertEqual(first["documents"][0]["path"], "AGENTS.MD")
        self.assertEqual(first["next_offset"], 1)
        second = server.call("snapshot_project_docs", {"side": "head", "offset": 1, "limit": 1})
        self.assertNotEqual(first["documents"], second["documents"])
        api = execute_tool("list_project_docs", {"query": "wiki", "side": "head", "limit": 1}, self.p.repositories, change)
        self.assertEqual(api["total"], 2)
        self.assertEqual(api["next_offset"], 1)

    def test_each_independent_deep_stage_receives_repository_contracts(self):
        change = self.documented_change()
        reviewer = self.p.reviews.create_reviewer({"name": "CLI docs", "kind": "claude_cli"})
        run = self.p.reviews.create_run({"change_id": change["id"], "reviewer_version_id": reviewer["id"],
                                       "strategy_id": "deep-v1"}, submit=False)
        outputs = stage_outputs()
        outputs["understand"]["tasks"][0]["paths"] = change["changed_files"]
        outputs["discover"]["candidates"] = []
        outputs["verify"]["verdicts"] = []
        outputs["consolidate"]["groups"] = []
        prompts = []
        def cli(config, change, repos, workspace, artifact, *args):
            prompts.append(config["_task_prompt"])
            return {"raw": json.dumps(outputs[artifact.name]), "usage": {}}
        with patch("reviewlab.strategies.run_cli", side_effect=cli):
            completed = self.p.reviews.perform(run["id"])
        self.assertEqual(completed["status"], "succeeded", completed.get("error"))
        self.assertEqual(len(prompts), 4)
        for prompt in prompts:
            self.assertIn("Head contract", prompt)
            self.assertIn("Base contract", prompt)
            self.assertIn("Cancellation releases", prompt)
            self.assertNotIn("EVALUATOR_ONLY_ANSWER", prompt)


class RepositoryContextLimitTests(unittest.TestCase):
    def test_preload_limits_and_read_failures_are_explicit_and_catalog_is_complete(self):
        class Repo:
            def files(self, change, side): return ["AGENTS.md", "docs/binary.md"]+[f"wiki/page{i:03}.md" for i in range(80)]
            def read(self, change, path, side, start, count):
                if path == "docs/binary.md": raise ValueError("binary text unavailable")
                return {"content": "Requirement\n"*400, "total_lines": 900}
        change = {"changed_files": ["Code.java"], "snapshots": {s: {"sha256": s} for s in ("base", "head")}}
        context = collect_context(Repo(), change)
        self.assertEqual(len(context["sides"]["head"]["catalog"]), 82)
        self.assertTrue(context["sides"]["head"]["documents"][0]["truncated"])
        self.assertTrue(context["sides"]["head"]["skipped"])
        self.assertTrue(context["sides"]["base"]["documents"])
        self.assertTrue(context["limitations"])
        self.assertTrue(prompt_context(context)["sides"]["head"]["catalog_truncated"])
        self.assertEqual(len(list_documents(context, "head", offset=64)["documents"]), 18)

    def test_unrelated_agents_and_private_paths_are_not_auto_loaded(self):
        rows = document_catalog(["AGENTS.md", "module/AGENTS.md", "other/AGENTS.MD", ".verification/wiki/answer.md"], ["module/code.java"])
        self.assertEqual({r["path"] for r in rows}, {"AGENTS.md", "module/AGENTS.md"})

    def test_readme_link_prioritizes_relevant_wiki_even_with_many_pages(self):
        class Repo:
            def files(self, change, side): return ["README.md", "wiki/Z requirement.md"]+[f"wiki/page{i:03}.md" for i in range(50)]
            def read(self, change, path, side, start, count):
                text = "[Rule](<wiki/Z requirement.md>) [broken](http://[invalid)" if path=="README.md" else "Contract"
                return {"content": text, "total_lines": 1}
        change = {"changed_files": ["Code.java"], "snapshots": {s: {"sha256": s} for s in ("base", "head")}}
        context = collect_context(Repo(), change)
        self.assertEqual(context["sides"]["head"]["documents"][1]["path"], "wiki/Z requirement.md")
