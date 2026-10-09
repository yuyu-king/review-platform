import tempfile
import threading
import unittest
import json
import urllib.request
from pathlib import Path
from tests.test_platform import Fixture, git
from reviewlab.domain import DomainError
from reviewlab.server import WorkbenchServer

class CommitPickerTests(Fixture):
    def test_detect_head_parent_and_metadata_without_modifying_repo(self):
        (self.repo/"calculator.py").write_text("uncommitted work")
        before=git(self.repo,"status","--porcelain")
        result=self.p.repositories.list_commits(str(self.repo))
        self.assertEqual(result["default_head_commit"],self.head)
        self.assertEqual(result["default_base_commit"],self.base)
        self.assertEqual(result["commits"][0]["sha"],self.head)
        self.assertEqual(result["commits"][0]["subject"],"remove guard")
        self.assertEqual(result["commits"][0]["author"],"ReviewLab Test")
        self.assertTrue(result["commits"][0]["authored_at"])
        self.assertEqual(git(self.repo,"status","--porcelain"),before)

    def test_pagination_keeps_default_commits_available(self):
        result=self.p.repositories.list_commits(str(self.repo),limit=1)
        self.assertTrue(result["has_more"])
        self.assertEqual(len(result["commits"]),1)
        self.assertEqual(result["next_offset"],1)
        self.assertEqual({c["sha"] for c in result["default_commits"]},{self.base,self.head})
        older=self.p.repositories.list_commits(str(self.repo),limit=1,offset=1)
        self.assertEqual(older["commits"][0]["sha"],self.base)
        self.assertFalse(older["has_more"])

    def test_detached_head_is_detected(self):
        git(self.repo,"checkout","--detach",self.base)
        result=self.p.repositories.list_commits(str(self.repo))
        self.assertIsNone(result["branch"])
        self.assertEqual(result["default_head_commit"],self.base)
        self.assertIsNone(result["default_base_commit"])

    def test_empty_repository_is_valid_with_no_commits(self):
        empty=self.root/"empty"
        empty.mkdir()
        git(empty,"init")
        result=self.p.repositories.list_commits(str(empty))
        self.assertEqual(result["commits"],[])
        self.assertIsNone(result["default_head_commit"])
        self.assertFalse(result["has_more"])

    def test_invalid_path_and_pagination_are_rejected(self):
        for repo in ("",str(self.root/"missing"),str(self.root)):
            with self.assertRaises(DomainError):
                self.p.repositories.list_commits(repo)
        with self.assertRaises(DomainError):
            self.p.repositories.list_commits(str(self.repo),limit=500)
        with self.assertRaises(DomainError):
            self.p.repositories.list_commits(str(self.repo),offset=-1)

    def test_commit_discovery_http_endpoint(self):
        server=WorkbenchServer(("127.0.0.1",0),self.p)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f"http://127.0.0.1:{server.server_port}"
        try:
            token=json.load(urllib.request.urlopen(url+"/api/session"))["data"]["token"]
            request=urllib.request.Request(url+"/api/repositories/commits",
                json.dumps({"repository_path":str(self.repo),"limit":1}).encode(),
                {"Content-Type":"application/json","X-ReviewLab-Token":token})
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status,200)
                result=json.load(response)["data"]
            self.assertEqual(result["default_base_commit"],self.base)
        finally:
            server.shutdown();server.server_close();thread.join()

if __name__=="__main__":
    unittest.main()
