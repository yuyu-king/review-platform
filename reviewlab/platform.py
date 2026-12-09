"""Composition root. The three engines depend on contracts, not each other's storage layouts."""
from pathlib import Path
from .store import Store
from .repository import RepositoryStore
from .change_service import ChangeService
from .dataset_engine import DatasetEngine
from .review_engine import ReviewEngine
from .evaluation_engine import EvaluationEngine
from .verification_worker import VerificationWorker

class Platform:
    def __init__(self, data_dir):
        self.store = Store(data_dir)
        self.store.interrupt_orphans()
        self.repositories = RepositoryStore(data_dir)
        self.changes = ChangeService(self.store, self.repositories)
        self.datasets = DatasetEngine(self.store, self.repositories, self.changes)
        self.reviews = ReviewEngine(self.store, self.repositories, self.datasets)
        self.evaluation = EvaluationEngine(self.store, self.reviews)
        self.verification = VerificationWorker(self.store, self.repositories, self.reviews)
        self.reviews.seed_reviewers()

    def state(self):
        store = self.store
        with store.lock:
            value = {
                "samples": store.list("samples"), "changes": store.list("changes"),
                "dataset_versions": store.list("dataset_versions"),
                "reviewer_versions": store.list("reviewer_versions"),
                "runs": store.list("runs"), "evaluations": store.list("evaluations"),
                "experiments": store.list("experiments"), "review_strategies": store.list("review_strategies"),
                "project_knowledge": store.list("project_knowledge"), "verifications": store.list("verifications")
            }
        value["reviewer_versions"] = [self.reviews.reviewer_status(r) for r in value["reviewer_versions"]]
        return value

    def close(self):
        self.verification.close()
        self.evaluation.close()
        self.reviews.close()
