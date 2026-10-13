import copy
import json
from .test_platform import Fixture, RAW
from reviewlab.domain import DomainError

class DuplicateTests(Fixture):
    def test_metadata_and_format_variations_reuse_candidate_and_keep_decision(self):
        self.mocked_run(purpose="annotation")
        sample=self.p.store.get("samples",self.sample["id"])
        first=sample["candidates"][0]
        self.p.datasets.annotate(sample["id"],{"candidate_id":first["id"],"finding":first["finding"],"status":"confirmed","reason":"checked"})
        variant=copy.deepcopy(RAW)
        variant.update(severity="medium",context_level="repo",evidence=[])
        variant["title"]="  "+variant["title"].replace(" ","  ")+"  "
        self.mocked_run(json.dumps({"summary":"", "findings":[variant]}),purpose="annotation")
        saved=self.p.store.get("samples",sample["id"])["candidates"]
        self.assertEqual(len(saved),1)
        self.assertEqual(saved[0]["status"],"confirmed")
        self.assertEqual(saved[0]["reason"],"checked")
        self.assertEqual(len(saved[0]["source_run_ids"]),2)

    def test_same_location_different_cause_remains_separate(self):
        self.mocked_run(purpose="annotation")
        other=copy.deepcopy(RAW);other["description"]="A distinct overflow issue at the same location."
        self.mocked_run(json.dumps({"summary":"", "findings":[other]}),purpose="annotation")
        self.assertEqual(len(self.p.store.get("samples",self.sample["id"])["candidates"]),2)

    def test_manual_merge_preserves_history_frozen_data_and_future_aliases(self):
        sample,version=self.confirmed_version()
        original_version=copy.deepcopy(version)
        target=sample["candidates"][0]
        variant=copy.deepcopy(RAW);variant["title"]="Unprotected division by zero"
        run=self.mocked_run(json.dumps({"summary":"", "findings":[variant]}),purpose="annotation")
        sample=self.p.store.get("samples",sample["id"])
        source=sample["candidates"][1]
        merged=self.p.datasets.merge_candidates(sample["id"],{"source_id":source["id"],"target_id":target["id"],"expected_revision":sample["revision"]})
        self.assertEqual(len(merged["candidates"]),1)
        kept=merged["candidates"][0]
        self.assertEqual(kept["finding"],target["finding"])
        self.assertEqual(kept["status"],"confirmed")
        self.assertEqual(kept["merged_candidates"][0]["candidate"],source)
        self.assertIn(run["id"],kept["source_run_ids"])
        self.assertEqual(self.p.store.get("dataset_versions",version["id"]),original_version)
        with self.assertRaises(DomainError):
            self.p.datasets.merge_candidates(sample["id"],{"source_id":source["id"],"target_id":target["id"],"expected_revision":sample["revision"]})
        self.mocked_run(json.dumps({"summary":"", "findings":[variant]}),purpose="annotation")
        self.assertEqual(len(self.p.store.get("samples",sample["id"])["candidates"]),1)

    def test_merge_rejects_unconfirmed_targets(self):
        self.mocked_run(purpose="annotation")
        variant=copy.deepcopy(RAW);variant["title"]="Another phrasing"
        self.mocked_run(json.dumps({"summary":"", "findings":[variant]}),purpose="annotation")
        sample=self.p.store.get("samples",self.sample["id"])
        target,source=sample["candidates"]
        for status in ("pending","uncertain","rejected"):
            sample=self.p.datasets.annotate(sample["id"],{"candidate_id":target["id"],"finding":target["finding"],"status":status})
            with self.assertRaisesRegex(DomainError,"已确认"):
                self.p.datasets.merge_candidates(sample["id"],{"source_id":source["id"],"target_id":target["id"],"expected_revision":sample["revision"]})
            self.assertEqual(len(self.p.store.get("samples",sample["id"])["candidates"]),2)

    def test_delete_excludes_repeated_results_without_changing_frozen_version(self):
        sample,version=self.confirmed_version()
        run=self.mocked_run(purpose="annotation")
        sample=self.p.store.get("samples",sample["id"])
        candidate=copy.deepcopy(sample["candidates"][0])
        with self.assertRaises(DomainError):
            self.p.datasets.delete_candidate(sample["id"],{"candidate_id":candidate["id"],"expected_revision":-1})
        saved=self.p.datasets.delete_candidate(sample["id"],{"candidate_id":candidate["id"],"expected_revision":sample["revision"]})
        self.assertEqual(saved["candidates"],[])
        self.assertEqual(saved["excluded_candidates"][0]["candidate"],candidate)
        self.mocked_run(purpose="annotation")
        self.assertEqual(self.p.store.get("samples",sample["id"])["candidates"],[])
        self.assertEqual(self.p.store.get("dataset_versions",version["id"]),version)
        self.assertEqual(self.p.store.get("runs",run["id"])["findings"],run["findings"])
