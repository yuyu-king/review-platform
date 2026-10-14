import json
import sys
import threading
import time
from unittest.mock import patch

from tests.test_platform import Fixture
from reviewlab.adapters import cli_command, cli_environment, run_cli


class CliDiagnosticTests(Fixture):
    def test_connection_timeout_is_reported_as_connection_problem(self):
        script = "import sys,json,time; sys.stdin.read(); print(json.dumps({'type':'error','message':'Reconnecting... 2/5 (request timed out)'}),flush=True); time.sleep(20)"
        with patch("reviewlab.adapters.cli_command", return_value=[sys.executable, "-c", script]):
            with self.assertRaisesRegex(TimeoutError, "模型服务连接"):
                run_cli({"kind": "codex_cli", "prompt": "test"}, self.change, self.p.repositories,
                        self.root/"input", self.root/"artifact", threading.Event(), time.monotonic()+.8, lambda event: None)

    def test_codex_keeps_required_code_mode_host_and_uses_recognized_settings(self):
        with patch("reviewlab.adapters.shutil.which", return_value="codex.exe"):
            command = cli_command({"kind": "codex_cli"}, self.root, self.root/"artifact")
        self.assertNotIn("features.code_mode_host=false", command)
        self.assertFalse(any(setting.startswith("tools.view_image=") for setting in command))
        self.assertIn("features.shell_tool=false", command)

    def test_explicit_process_proxy_wins_over_windows_settings(self):
        with patch.dict("os.environ", {"HTTPS_PROXY": "http://explicit:8888"}, clear=True), \
                patch("reviewlab.adapters.windows_proxy_settings", return_value={"HTTPS_PROXY": "http://system:1234"}) as system:
            env, source = cli_environment()
        self.assertEqual(env["HTTPS_PROXY"], "http://explicit:8888")
        self.assertEqual(source, "process")
        system.assert_not_called()

    def test_configured_system_proxy_is_used_without_process_proxy(self):
        with patch.dict("os.environ", {}, clear=True), patch("reviewlab.adapters.windows_proxy_settings",
                return_value={"HTTPS_PROXY": "http://system:1234", "HTTP_PROXY": "http://system:1234"}):
            env, source = cli_environment()
        self.assertEqual(env["HTTPS_PROXY"], "http://system:1234")
        self.assertEqual(source, "windows_system")
        self.assertIn("127.0.0.1", env["NO_PROXY"])
