import unittest
from reviewlab.context_search import search_files
from reviewlab.adapters import execute_tool


class ContextSearchTests(unittest.TestCase):
    def test_match_after_3000th_file_is_not_lost(self):
        files = [f"src/{i:05}.java" for i in range(3100)]
        result = search_files(files, lambda p: ["TARGET" if p == files[-1] else "nothing"], "target")
        self.assertEqual(result["matches"][0]["path"], files[-1])
        self.assertFalse(result["truncated"])

    def test_case_glob_pagination_and_skipped_are_explicit(self):
        content = {"src/A.java": ["Foo", "foo", "FOO"], "test/A.java": ["Foo"]}
        read = lambda p: content[p]
        first = search_files(content, read, "foo", path="src/*", limit=2)
        self.assertEqual(first["next_offset"], 2)
        second = search_files(content, read, "foo", path="src/*", limit=2, offset=first["next_offset"])
        self.assertEqual(second["matches"][0]["line"], 3)
        self.assertIsNone(second["next_offset"])
        self.assertEqual(len(search_files(content, read, "foo", case_sensitive=True)["matches"]), 1)
        def failed(_): raise ValueError("binary")
        self.assertEqual(len(search_files(content, failed, "foo")["skipped"]), 2)

    def test_search_rejects_escape_and_honors_cancellation(self):
        with self.assertRaises(ValueError):
            search_files([], lambda _: [], "foo", path="../reference.json")
        def cancel(): raise TimeoutError()
        with self.assertRaises(TimeoutError):
            search_files(["a"], lambda _: [], "foo", check=cancel)
