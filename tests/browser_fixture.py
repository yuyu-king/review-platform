"""Local-only deterministic gateway and isolated server for browser smoke tests."""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .test_platform import RAW, RESULT, git
from reviewlab.platform import Platform
from reviewlab.server import WorkbenchServer

root = Path(__file__).resolve().parent.parent / ".verification"
root.mkdir(exist_ok=True)
temporary = tempfile.TemporaryDirectory(prefix="browser-", dir=root)
workspace = Path(temporary.name)
repo = workspace / "source"
repo.mkdir()
git(repo, "init")
git(repo, "config", "user.name", "Browser Fixture")
git(repo, "config", "user.email", "browser@localhost")
(repo/"calculator.py").write_text("def divide(a, b):\n    if b == 0:\n        return None\n    return a / b\n")
(repo/"src/nested").mkdir(parents=True)
(repo/"src/nested/old name.txt").write_text("rename only\n")
(repo/"src/obsolete.txt").write_text("deleted\n")
(repo/"src/image.bin").write_bytes(b"\x00before")
(repo/"AGENTS.md").write_text("Division must handle zero safely. See [contract](wiki/Home.md).\n", encoding="utf-8")
(repo/"wiki").mkdir()
(repo/"wiki/Home.md").write_text("A zero divisor returns None.\n", encoding="utf-8")
git(repo, "add", ".")
git(repo, "commit", "-m", "base")
base = git(repo, "rev-parse", "HEAD")
(repo/"calculator.py").write_text("def divide(a, b):\n    return a / b\n")
(repo/"src/nested/old name.txt").rename(repo/"src/nested/new name.txt")
(repo/"src/obsolete.txt").unlink()
(repo/"src/nested/新增.txt").write_text("new nested content\n", encoding="utf-8")
(repo/"src/image.bin").write_bytes(b"\x00after")
git(repo, "add", ".")
git(repo, "commit", "-m", "head")
head = git(repo, "rev-parse", "HEAD")

class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        raw = json.dumps({"choices": [{"message": {"role": "assistant", "content": RESULT},
                                      "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 15, "completion_tokens": 20}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

platform = Platform(workspace/"data")
gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
server = WorkbenchServer(("127.0.0.1", 4318), platform)
thread = threading.Thread(target=gateway.serve_forever, daemon=True)
thread.start()
deep_fixture = {}
if os.environ.get("REVIEWLAB_DEEP_FIXTURE") == "1":
    from unittest.mock import patch
    from .test_deep_review import stage_outputs
    sample = platform.datasets.import_sample({"repository_path": str(repo), "base_commit": base, "head_commit": head})
    change = platform.store.get("changes", sample["change_id"])
    reviewer = platform.reviews.create_reviewer({"name": "Mock CLI", "kind": "claude_cli"})
    run = platform.reviews.create_run({"change_id": change["id"], "reviewer_version_id": reviewer["id"], "strategy_id": "deep-v1"}, submit=False)
    outputs = stage_outputs()
    outputs["understand"]["tasks"][0]["paths"] = change["changed_files"]
    def fake_cli(config, change, repo, workspace, artifact, *args):
        return {"raw": json.dumps(outputs[artifact.name]), "usage": {"input_tokens": 5}}
    with patch("reviewlab.strategies.run_cli", side_effect=fake_cli):
        completed = platform.reviews.perform(run["id"])
    assert completed["status"] == "succeeded", completed
    deep_fixture = {"deep_run_id": run["id"], "sample_id": sample["id"]}
(root/"browser-fixture.json").write_text(json.dumps({
    "pid": os.getpid(), "repository_path": str(repo), "base": base, "head": head,
    "url": "http://localhost:4318", "api_url": f"http://127.0.0.1:{gateway.server_port}/v1",
    "finding": RAW, **deep_fixture
}), encoding="utf-8")
print("Browser fixture ready on :4318", flush=True)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
finally:
    server.server_close()
    gateway.shutdown()
    gateway.server_close()
    platform.close()
    temporary.cleanup()
