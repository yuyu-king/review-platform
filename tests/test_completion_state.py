import threading
from unittest.mock import patch
from tests.test_platform import Fixture, RESULT


class CompletionStateTests(Fixture):
    def test_annotation_completion_never_exposes_empty_opinions(self):
        reviewer = self.api_reviewer()
        run = self.p.reviews.create_run({"change_id": self.change["id"], "reviewer_version_id": reviewer["id"],
                                         "purpose": "annotation"}, submit=False)
        entered, release, state_ready = threading.Event(), threading.Event(), threading.Event()
        snapshots = []
        original = self.p.datasets.add_candidates
        def delayed(value):
            entered.set()
            if not release.wait(5): raise RuntimeError("Test release missing")
            return original(value)
        def read():
            snapshots.append(self.p.state())
            state_ready.set()
        with patch("reviewlab.review_engine.run_api", return_value={"raw": RESULT, "usage": {}}), \
                patch.object(self.p.reviews, "reviewer_status", side_effect=lambda value: value), \
                patch.object(self.p.datasets, "add_candidates", side_effect=delayed):
            worker = threading.Thread(target=self.p.reviews.perform, args=(run["id"],))
            worker.start()
            reader = None
            try:
                self.assertTrue(entered.wait(3))
                reader = threading.Thread(target=read)
                reader.start()
                if state_ready.wait(1):
                    value = next(r for r in snapshots[0]["runs"] if r["id"] == run["id"])
                    sample = next(s for s in snapshots[0]["samples"] if s["id"] == self.sample["id"])
                    self.assertFalse(value["status"] == "succeeded" and not sample["candidates"],
                                     "Polling stops on succeeded while the AI opinions are still empty")
            finally:
                release.set()
                worker.join(5)
                if reader: reader.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.p.store.get("runs", run["id"])["status"], "succeeded")
        self.assertEqual(len(self.p.store.get("samples", self.sample["id"])["candidates"]), 1)
