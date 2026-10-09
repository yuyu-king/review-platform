"""Composition root. The three engines depend on contracts, not each other's storage layouts."""
from pathlib import Path
from .store import Store
from .repository import RepositoryStore
from .dataset_engine import DatasetEngine
from .review_engine import ReviewEngine
from .evaluation_engine import EvaluationEngine

class Platform:
    def __init__(self, data_dir):
        self.store = Store(data_dir)
        self.store.interrupt_orphans()
        self.repositories = RepositoryStore(data_dir)
        self.datasets = DatasetEngine(self.store, self.repositories)
        self.reviews = ReviewEngine(self.store, self.repositories, self.datasets)
        self.evaluation = EvaluationEngine(self.store, self.reviews)
        self.reviews.seed_reviewers()

    def state(self):
        store = self.store
        return {
            "samples": store.list("samples"), "changes": store.list("changes"),
            "dataset_versions": store.list("dataset_versions"),
            "reviewer_versions": [self.reviews.reviewer_status(r) for r in store.list("reviewer_versions")],
            "runs": store.list("runs"), "evaluations": store.list("evaluations"),
            "experiments": store.list("experiments")
        }

    def close(self):
        self.evaluation.close()
        self.reviews.close()
