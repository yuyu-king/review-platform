"""Deterministic local CLI stand-in for the codeagent startup warning."""
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from reviewlab.adapters import cli_command, run_cli
from reviewlab.review_engine import ReviewEngine
from reviewlab.store import Store

class CodeagentTests(unittest.TestCase):
    def test_opt_in_reaches_cli_and_silences_safe_check_warning(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            engine=ReviewEngine(Store(root/"data"), None, None)
            try:
                reviewer=engine.create_reviewer({"name":"codeagent", "kind":"claude_cli",
                    "executable":"codeagent.exe", "skip_safe_check":True})
                config=reviewer["config"]
                class Repository:
                    def unpack(self, change, workspace): workspace.mkdir()
                change={"diff":"", "changed_files":[], "resolved_diff_base_commit":"b", "head_commit":"h", "repository_name":"test", "comparison_mode":"direct"}
                real_popen=subprocess.Popen
                stub='import sys,json;sys.stdin.read();ok="--skip-safe-check" in sys.argv;print(json.dumps({"result":"done"}) if ok else "",flush=True);print("" if ok else "pass --skip-safe-check to silence this warning",file=sys.stderr);sys.exit(0 if ok else 1)'
                def launch(command, **kwargs):
                    return real_popen([sys.executable,"-c",stub,*command[1:]], **kwargs)
                with patch("reviewlab.adapters.shutil.which",return_value="codeagent.exe"), patch("reviewlab.adapters.subprocess.Popen",side_effect=launch):
                    result=run_cli(config,change,Repository(),root/"input",root/"artifact",threading.Event(),time.monotonic()+10,lambda _:None)
                self.assertEqual(result["raw"],"done")
                self.assertNotIn("--skip-safe-check",(root/"artifact/stderr.log").read_text())
            finally: engine.close()

    def test_codex_capacity_error_in_stdout_is_reported_with_empty_stderr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            class Repository:
                def unpack(self, change, workspace): workspace.mkdir()
            change={"diff":"", "changed_files":[], "resolved_diff_base_commit":"b", "head_commit":"h", "repository_name":"test", "comparison_mode":"direct"}
            real_popen=subprocess.Popen
            stub='import sys,json;sys.stdin.read();print(json.dumps({"type":"turn.failed","error":{"message":"Selected model is at capacity. Please try a different model."}}),flush=True);sys.exit(1)'
            def launch(command, **kwargs):
                return real_popen([sys.executable,"-c",stub], **kwargs)
            with patch("reviewlab.adapters.shutil.which",return_value="codex.exe"), patch("reviewlab.adapters.subprocess.Popen",side_effect=launch):
                with self.assertRaisesRegex(ValueError, "模型.*容量不足"):
                    run_cli({"kind":"codex_cli"},change,Repository(),root/"input",root/"artifact",threading.Event(),time.monotonic()+10,lambda _:None)
            self.assertEqual((root/"artifact/stderr.log").read_text(), "")

    def test_default_claude_and_codex_do_not_get_custom_flag(self):
        with patch("reviewlab.adapters.shutil.which",return_value="cli.exe"):
            for kind in ("claude_cli","codex_cli"):
                args=cli_command({"kind":kind},Path("input"),Path("artifact"))
                self.assertNotIn("--skip-safe-check",args)
            args=cli_command({"kind":"codex_cli","skip_safe_check":True},Path("input"),Path("artifact"))
            self.assertNotIn("--skip-safe-check",args)

if __name__=="__main__": unittest.main()
