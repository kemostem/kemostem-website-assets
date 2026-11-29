import json
import os
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import server  # noqa: E402
from fake_ollama import FakeOllama, text_reply, tool_reply  # noqa: E402


def events(resp):
    out = []
    for block in resp.get_data(as_text=True).split("\n\n"):
        if block.startswith("data: "):
            out.append(json.loads(block[6:]))
    return out


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self._old = server.CONFIG
        server.CONFIG = {**self._old, "model": "fake", "ollama_url": self.fake.url, "workdir": self.d}
        server.SESSIONS.clear()
        server.LOCKS.clear()
        self.client = server.app.test_client()

    def tearDown(self):
        server.CONFIG = self._old
        self.fake.close()
        self._tmp.cleanup()

    def post(self, message="hi", sid="s1", **extra):
        return self.client.post("/api/chat", json={"session_id": sid, "message": message, **extra})

    def test_index_and_info(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"mini-coder", page.data)
        page.close()
        self.assertEqual(self.client.get("/api/info").get_json(), {"model": "fake"})

    def test_chat_streams_delta_stats_done(self):
        self.fake.script = [text_reply("Hel", "lo")]
        resp = self.post()
        self.assertEqual(resp.headers["Cache-Control"], "no-cache")
        evs = events(resp)
        self.assertEqual([e["text"] for e in evs if e["type"] == "delta"], ["Hel", "lo"])
        self.assertEqual(next(e for e in evs if e["type"] == "stats")["gen_tps"], 25.0)
        self.assertEqual(evs[-1], {"type": "done", "text": "Hello"})
        self.assertEqual(server.SESSIONS["s1"][-1], {"role": "assistant", "content": "Hello"})

    def test_memory_carries_across_messages(self):
        self.fake.script = [text_reply("one"), text_reply("two")]
        events(self.post("first"))  # consume the stream so turn 1 is fully done
        events(self.post("second"))
        sent = self.fake.requests[1]["messages"]
        self.assertEqual([m["content"] for m in sent if m["role"] == "user"], ["first", "second"])

    def test_file_edits_are_off_by_default_and_on_with_checkbox(self):
        args = {"path": "new.txt", "content": "made"}
        self.fake.script = [tool_reply("write_file", args), text_reply("ok")]
        evs = events(self.post())
        self.assertTrue(any(e["type"] == "tool" and e["name"] == "write_file" for e in evs))
        self.assertFalse(os.path.exists(os.path.join(self.d, "new.txt")))
        self.fake.script = [tool_reply("write_file", args), text_reply("ok")]
        events(self.post(sid="s2", allow_writes=True))
        with open(os.path.join(self.d, "new.txt")) as fh:
            self.assertEqual(fh.read(), "made")

    def test_shell_is_off_by_default(self):
        self.fake.script = [tool_reply("run_command", {"command": "echo hi"}), text_reply("ok")]
        events(self.post())  # read the whole stream so the turn has finished
        tool_msg = [m for m in server.SESSIONS["s1"] if m["role"] == "tool"][0]
        self.assertIn("disabled", tool_msg["content"])

    def test_unexpected_exception_returns_error_instead_of_hanging(self):
        with mock.patch.object(server.Agent, "chat", side_effect=RuntimeError("boom")):
            evs = events(self.post())
        self.assertEqual(evs[-1]["type"], "error")
        self.assertIn("boom", evs[-1]["text"])
        self.assertEqual(server.SESSIONS["s1"], [])  # failed message is not kept in memory
        # and the session is usable again (lock was released)
        self.fake.script = [text_reply("back")]
        self.assertEqual(events(self.post())[-1], {"type": "done", "text": "back"})

    def test_ollama_down_gives_friendly_error(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        server.CONFIG = {**server.CONFIG, "ollama_url": f"http://127.0.0.1:{port}"}
        evs = events(self.post())
        self.assertEqual(evs[-1]["type"], "error")
        self.assertIn("Could not reach Ollama", evs[-1]["text"])

    def test_busy_session_and_empty_message(self):
        lock = server._lock_for("busy")
        lock.acquire()
        try:
            evs = events(self.post(sid="busy"))
        finally:
            lock.release()
        self.assertIn("Still working", evs[0]["text"])
        self.assertEqual(events(self.post(message="   "))[0]["text"], "Empty message.")

    def test_attachments_are_saved_and_mentioned(self):
        self.fake.script = [text_reply("got it")]
        events(self.post(message="", attachments=[{"name": "notes.txt", "content": "hello"}]))
        updir = os.path.join(self.d, "uploads")
        files = os.listdir(updir)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].endswith("_notes.txt"))
        with open(os.path.join(updir, files[0]), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        user_msg = [m for m in server.SESSIONS["s1"] if m["role"] == "user"][0]
        self.assertIn("uploads/" + files[0], user_msg["content"])

    def test_attachment_names_are_sanitized_and_capped(self):
        self.fake.script = [text_reply("ok")]
        many = [{"name": f"n{i}.txt", "content": "x"} for i in range(10)]
        events(self.post(message="see this", attachments=[{"name": "../evil.sh", "content": "x"}] + many))
        files = sorted(os.listdir(os.path.join(self.d, "uploads")))
        self.assertEqual(len(files), 5)
        self.assertFalse(any(".." in f or "/" in f for f in files))

    def test_small_attachment_is_inlined_and_big_one_gets_a_reading_hint(self):
        self.fake.script = [text_reply("ok")]
        big = "\n".join(f"line {i}" for i in range(2000))
        events(self.post(message="look", attachments=[{"name": "s.txt", "content": "tiny body"},
                                                      {"name": "big.log", "content": big}]))
        msg = [m for m in server.SESSIONS["s1"] if m["role"] == "user"][0]["content"]
        self.assertIn("tiny body", msg)                       # no tool round needed for small files
        self.assertNotIn("line 1999", msg)                    # big file is not pasted in
        self.assertIn("2000 lines", msg)
        self.assertIn("start_line", msg)

    def test_same_name_twice_in_one_request_does_not_overwrite(self):
        self.fake.script = [text_reply("ok")]
        events(self.post(message="x", attachments=[{"name": "a.txt", "content": "first"},
                                                   {"name": "a.txt", "content": "second"}]))
        updir = os.path.join(self.d, "uploads")
        texts = sorted(open(os.path.join(updir, f), encoding="utf-8").read() for f in os.listdir(updir))
        self.assertEqual(texts, ["first", "second"])

    def test_rejected_request_saves_no_files(self):
        lock = server._lock_for("busy")
        lock.acquire()
        try:
            evs = events(self.post(sid="busy", attachments=[{"name": "a.txt", "content": "hello"}]))
        finally:
            lock.release()
        self.assertIn("Still working", evs[0]["text"])
        self.assertFalse(os.path.exists(os.path.join(self.d, "uploads")))
        self.assertFalse(server.SESSIONS.get("busy"))

    def test_session_file_is_written_atomically_and_survives_a_save_error(self):
        self.fake.script = [text_reply("fine")]
        evs = events(self.post())
        self.assertEqual(evs[-1]["type"], "done")
        self.assertFalse(os.path.exists(server._sessions_path() + ".tmp"))
        # a failing save must not pop the reply from history or turn the answer into an error
        self.fake.script = [text_reply("again")]
        with mock.patch.object(server.json, "dump", side_effect=TypeError("boom")):
            evs = events(self.post())
        self.assertEqual(evs[-1], {"type": "done", "text": "again"})
        self.assertEqual(server.SESSIONS["s1"][-1]["content"], "again")

    def test_oversized_request_is_refused_with_a_message(self):
        resp = self.client.post("/api/chat", data=b"x" * (9 * 1024 * 1024), content_type="application/json")
        self.assertIn("too large", events(resp)[0]["text"])

    def test_sessions_persist_across_restart(self):
        self.fake.script = [text_reply("remembered")]
        events(self.post())
        self.assertTrue(os.path.isfile(server._sessions_path()))
        server.SESSIONS.clear()  # simulate a restart
        server.load_sessions()
        self.assertEqual(server.SESSIONS["s1"][-1], {"role": "assistant", "content": "remembered"})

    def test_reset_removes_persisted_session(self):
        self.fake.script = [text_reply("x")]
        events(self.post())
        self.client.post("/api/reset", json={"session_id": "s1"})
        server.SESSIONS.clear()
        server.load_sessions()
        self.assertNotIn("s1", server.SESSIONS)

    def test_reset_endpoint_clears_session(self):
        self.fake.script = [text_reply("x")]
        self.post()
        self.assertTrue(server.SESSIONS["s1"])
        self.assertEqual(self.client.post("/api/reset", json={"session_id": "s1"}).get_json(), {"ok": True})
        self.assertNotIn("s1", server.SESSIONS)


if __name__ == "__main__":
    unittest.main()
