"""Import and persist ChangeSpecs independently of dataset samples."""
from threading import Lock


class ChangeService:
    def __init__(self, store, repositories):
        self.store = store
        self.repositories = repositories
        self._import_lock = Lock()

    def import_change(self, payload):
        # Concurrent imports can capture the same Git snapshot.
        with self._import_lock:
            change = self.repositories.import_change(
                payload.get("repository_path"), payload.get("base_commit"), payload.get("head_commit"),
                payload.get("comparison_mode", "direct"), payload.get("title", ""))
        return self.store.put("changes", change)
