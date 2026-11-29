import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)

from fake_ollama import FakeOllama, text_reply, tool_reply  # noqa: E402


class CliTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.cfg = os.path.join(self.d, "config.json")
        with open(self.cfg, "w") as fh:
            json.dump({"model": "fake", "ollama_url": self.fake.url}, fh)

    def tearDown(self):
        self.fake.close()
        self._tmp.cleanup()

    def run_cli(self, stdin, *args):
        env = {**os.environ, "MINI_CODER_CONFIG": self.cfg}
        return subprocess.run([sys.executable, os.path.join(ROOT, "cli.py"), *args], input=stdin,
                              capture_output=True, text=True, env=env, timeout=60, cwd=self.d)

    def test_chat_reply_and_speed_line(self):
        self.fake.script = [text_reply("Hello ", "from the fake model")]
        out = self.run_cli("hi\nexit\n").stdout
        self.assertIn("Hello from the fake model", out)
        self.assertIn("25.0 tok/s", out)
        self.assertIn("folder: .", out)

    def test_project_dir_argument_and_permission_prompt(self):
        proj = os.path.join(self.d, "proj")
        os.makedirs(proj)
        self.fake.script = [tool_reply("write_file", {"path": "a.txt", "content": "x"}), text_reply("denied, ok")]
        res = self.run_cli("make a file\nn\nexit\n", proj)
        self.assertIn(f"folder: {proj}", res.stdout)
        self.assertIn("[permission] Create file", res.stdout)
        self.assertFalse(os.path.exists(os.path.join(proj, "a.txt")))  # answered "n"
        self.fake.script = [tool_reply("write_file", {"path": "a.txt", "content": "x"}), text_reply("done")]
        self.run_cli("make a file\ny\nexit\n", proj)
        self.assertTrue(os.path.exists(os.path.join(proj, "a.txt")))  # answered "y"

    def test_errors_do_not_crash_the_session(self):
        res = self.run_cli("hello\n/reset\n/tools\nexit\n")  # script empty -> fake still answers
        self.assertEqual(res.returncode, 0)
        self.assertIn("Memory cleared.", res.stdout)
        self.assertIn("edit_file:", res.stdout)
        self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
