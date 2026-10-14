import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from reviewlab.adapters import run_cli
from reviewlab.domain import DomainError
from reviewlab.snapshot_mcp import SnapshotTools
from reviewlab.adapters import cli_command

class BlockedReadTests(unittest.TestCase):
    def test_policy_blocked_empty_review_is_not_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);artifact=root/"artifacts"
            class Repo:
                def unpack(self, change, workspace): workspace.mkdir()
            change={"repository_name":"case","resolved_diff_base_commit":"b","head_commit":"h","comparison_mode":"direct","changed_files":["Case.java"],"diff":"test"}
            stub='import sys,json;from pathlib import Path;sys.stdin.read();Path(sys.argv[1]).write_text(json.dumps({"summary":"Snapshot file reads were blocked by execution policy; coverage is limited.","findings":[]}));print("exec_command failed: rejected: blocked by policy",file=sys.stderr)'
            with patch("reviewlab.adapters.cli_command",return_value=[sys.executable,"-c",stub,str(artifact/"answer.json")]):
                with self.assertRaisesRegex(DomainError,"快照"):
                    run_cli({"kind":"codex_cli"},change,Repo(),root/"input",artifact,threading.Event(),time.monotonic()+10,lambda _:None)

class SnapshotToolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/"base").mkdir();(self.root/"head").mkdir()
        (self.root/"head/Case.java").write_text("class Case {\n  void hello() {}\n}\n",encoding="utf-8")
        (self.root/"reference.json").write_text("GROUND_TRUTH_SECRET")
        self.server=SnapshotTools(self.root,self.root/"audit.jsonl")
    def tearDown(self):self.temp.cleanup()
    def test_read_search_and_pagination(self):
        result=self.server.call("snapshot_read",{"side":"head","path":"Case.java","start":2,"count":1})
        self.assertEqual(result["lines"],[{"line":2,"text":"  void hello() {}"}])
        self.assertEqual(self.server.call("snapshot_search",{"side":"head","query":"hello"})["matches"][0]["line"],2)
        self.assertEqual(self.server.call("snapshot_list",{"side":"head","limit":1})["files"],["Case.java"])
        self.assertEqual(len((self.root/"audit.jsonl").read_text().splitlines()),3)
    def test_outside_paths_unknown_tools_and_binary_files_rejected(self):
        for path in ("../reference.json","/etc/passwd","C:/secret","base/../Case.java"):
            with self.assertRaises(ValueError):self.server.call("snapshot_read",{"side":"head","path":path})
        with self.assertRaises(ValueError):self.server.call("shell",{"side":"head"})
        (self.root/"head/image.bin").write_bytes(b"\x00x")
        with self.assertRaises(ValueError):self.server.call("snapshot_read",{"side":"head","path":"image.bin"})
        self.assertFalse((self.root/"audit.jsonl").exists())
    def test_stdio_protocol_reads_snapshot_without_shell(self):
        script=Path(__file__).resolve().parents[1]/"reviewlab/snapshot_mcp.py"
        messages=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26"}},
          {"jsonrpc":"2.0","method":"notifications/initialized"},
          {"jsonrpc":"2.0","id":2,"method":"tools/list"},
          {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"snapshot_read","arguments":{"side":"head","path":"Case.java"}}}]
        result=subprocess.run([sys.executable,"-I","-X","utf8",str(script),"--workspace",str(self.root)],input="\n".join(json.dumps(m) for m in messages)+"\n",text=True,capture_output=True,encoding="utf-8",timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        replies=[json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies],[1,2,3])
        self.assertFalse(replies[-1]["result"]["isError"])
        self.assertIn("hello",replies[-1]["result"]["content"][0]["text"])
        self.assertNotIn("GROUND_TRUTH_SECRET",result.stdout)
    def test_cli_command_keeps_read_only_and_registers_snapshot_server(self):
        with patch("reviewlab.adapters.shutil.which",return_value="codex.exe"):
            command=cli_command({"kind":"codex_cli"},self.root,self.root/"artifact")
        self.assertEqual(command[command.index("--sandbox")+1],"read-only")
        self.assertTrue(any(arg.startswith("mcp_servers.reviewlab_snapshots.command=") for arg in command))
        self.assertTrue(any(arg=="mcp_servers.reviewlab_snapshots.required=true" for arg in command))
        self.assertEqual(command[-1],"-")
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox",command)
        self.assertIn("features.shell_tool=false", command)
        self.assertIn('web_search="disabled"', command)
        self.assertIn("features.plugins=false", command)
        with patch("reviewlab.adapters.shutil.which",return_value="claude.exe"):
            command=cli_command({"kind":"claude_cli"},self.root,self.root/"artifact")
        self.assertEqual(command[command.index("--tools")+1], "")
        self.assertEqual(command[command.index("--allowedTools")+1], "mcp__reviewlab_snapshots__*")
        config=json.loads(command[command.index("--mcp-config")+1])
        self.assertEqual(set(config["mcpServers"]), {"reviewlab_snapshots"})

if __name__=="__main__":unittest.main()
