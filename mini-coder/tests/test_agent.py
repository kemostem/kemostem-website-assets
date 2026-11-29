import os
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import agent as A  # noqa: E402
import tools as T  # noqa: E402
from fake_ollama import (FakeOllama, error_reply, raw_chunks, text_reply,  # noqa: E402
                         tool_reply)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.deltas, self.tools_called, self.stats = [], [], []

    def tearDown(self):
        self.fake.close()
        self._tmp.cleanup()

    def make(self, **cfg):
        config = {"model": "fake", "ollama_url": self.fake.url, "workdir": self.d}
        config.update(cfg)
        return A.Agent(config,
                       on_delta=self.deltas.append,
                       on_tool=lambda n, a: self.tools_called.append(n),
                       on_stats=self.stats.append)

    def ask(self, agent, text="hi"):
        return agent.chat([{"role": "user", "content": text}])

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    # ---- basics
    def test_plain_answer_streams_and_reports_stats(self):
        self.fake.script = [text_reply("Sure, ", "here you go")]
        reply, new = self.ask(self.make())
        self.assertEqual(reply, "Sure, here you go")
        self.assertEqual(self.deltas, ["Sure, ", "here you go"])  # streamed live, not buffered
        self.assertEqual(new, [{"role": "assistant", "content": "Sure, here you go"}])
        self.assertEqual(self.stats[-1]["gen_tps"], 25.0)
        self.assertEqual(self.stats[-1]["prompt_tps"], 400.0)

    def test_request_carries_speed_and_quality_options(self):
        self.fake.script = [text_reply("ok")]
        self.ask(self.make())
        req = self.fake.requests[0]
        self.assertEqual(req["options"]["num_ctx"], 16384)
        self.assertEqual(req["options"]["temperature"], 0.2)
        self.assertEqual(req["options"]["num_predict"], 4096)
        self.assertEqual(req["keep_alive"], "30m")
        self.assertNotIn("think", req)
        self.assertEqual(req["messages"][0]["role"], "system")
        self.assertIn(os.path.abspath(self.d), req["messages"][0]["content"])
        self.assertEqual(len(req["tools"]), len(T.schemas()))

    def test_config_overrides_and_think_passthrough(self):
        self.fake.script = [text_reply("ok")]
        self.ask(self.make(num_ctx=4096, keep_alive="1h", temperature=0.5, think=False))
        req = self.fake.requests[0]
        self.assertEqual(req["options"]["num_ctx"], 4096)
        self.assertEqual(req["keep_alive"], "1h")
        self.assertIs(req["think"], False)

    # ---- tool calls
    def test_native_tool_call_roundtrip(self):
        self.write("hello.txt", "hi there\n")
        self.fake.script = [tool_reply("read_file", {"path": "hello.txt"}), text_reply("It says hi")]
        reply, new = self.ask(self.make())
        self.assertEqual(reply, "It says hi")
        self.assertEqual(self.tools_called, ["read_file"])
        second = self.fake.requests[1]["messages"]
        tool_msg = second[-1]
        self.assertEqual(tool_msg["role"], "tool")
        self.assertEqual(tool_msg["tool_name"], "read_file")
        self.assertIn("1: hi there", tool_msg["content"])
        self.assertFalse(tool_msg["content"].startswith("{"))  # plain text, not a JSON wrapper
        self.assertEqual([m["role"] for m in new], ["assistant", "tool", "assistant"])

    def test_text_form_tool_call_is_executed_and_not_shown(self):
        self.fake.script = [
            text_reply('<tool_call>\n{"name": "list_dir", ', '"arguments": {"path": "."}}\n</tool_call>'),
            text_reply("done"),
        ]
        reply, new = self.ask(self.make())
        self.assertEqual(reply, "done")
        self.assertEqual(self.tools_called, ["list_dir"])
        self.assertEqual("".join(self.deltas), "done")  # raw JSON never leaked to the screen
        self.assertEqual(new[0]["tool_calls"][0]["function"]["arguments"], {"path": "."})

    def test_bare_json_tool_call_and_fenced_json(self):
        self.write("hello.txt", "yo\n")
        self.fake.script = [
            text_reply('{"name":"read_file","arguments":{"path":"hello.txt"}}'),
            text_reply('```json\n{"name": "list_dir", "parameters": {"path": "."}}\n```'),
            text_reply("finished"),
        ]
        reply, _ = self.ask(self.make())
        self.assertEqual(reply, "finished")
        self.assertEqual(self.tools_called, ["read_file", "list_dir"])
        self.assertEqual("".join(self.deltas), "finished")

    def test_json_answer_is_not_mistaken_for_a_tool_call(self):
        self.fake.script = [text_reply('{"answer": 42}')]
        reply, new = self.ask(self.make())
        self.assertEqual(reply, '{"answer": 42}')
        self.assertEqual("".join(self.deltas), '{"answer": 42}')
        self.assertNotIn("tool_calls", new[0])
        self.assertEqual(self.tools_called, [])

    def test_unknown_tool_name_in_text_is_plain_text(self):
        text = '{"name": "launch_missiles", "arguments": {}}'
        self.fake.script = [text_reply(text)]
        reply, _ = self.ask(self.make())
        self.assertEqual(reply, text)
        self.assertEqual("".join(self.deltas), text)

    def test_code_block_answer_streams_immediately(self):
        self.fake.script = [text_reply("```", "python\nprint(1)\n```")]
        reply, _ = self.ask(self.make())
        self.assertEqual(reply, "```python\nprint(1)\n```")
        self.assertEqual("".join(self.deltas), reply)

    def test_text_before_a_native_tool_call_is_shown(self):
        self.fake.script = [tool_reply("list_dir", {"path": "."}, content="Let me look."), text_reply("ok")]
        self.ask(self.make())
        self.assertEqual("".join(self.deltas), "Let me look.ok")

    # ---- loop guards
    def test_duplicate_read_only_call_is_blocked(self):
        self.write("a.txt", "A\n")
        call = {"path": "a.txt"}
        self.fake.script = [tool_reply("read_file", call), tool_reply("read_file", call), text_reply("ok")]
        _, new = self.ask(self.make())
        tool_msgs = [m for m in new if m["role"] == "tool"]
        self.assertIn("1: A", tool_msgs[0]["content"])
        self.assertEqual(tool_msgs[1]["content"], A.DUPLICATE_NOTE)

    def test_rereading_after_a_write_is_allowed(self):
        self.write("a.txt", "old\n")
        read = {"path": "a.txt"}
        self.fake.script = [
            tool_reply("read_file", read),
            tool_reply("edit_file", {"path": "a.txt", "old_text": "old", "new_text": "new"}),
            tool_reply("read_file", read),
            text_reply("done"),
        ]
        _, new = self.ask(self.make())
        tool_msgs = [m["content"] for m in new if m["role"] == "tool"]
        self.assertIn("1: old", tool_msgs[0])
        self.assertIn("Edited", tool_msgs[1])
        self.assertIn("1: new", tool_msgs[2])

    def test_tool_round_limit_ends_with_a_progress_summary(self):
        self.fake.script = [tool_reply("list_dir", {"path": "."}), tool_reply("list_dir", {"path": "src"}),
                            text_reply("So far: found src/, nothing changed yet.")]
        reply, new = self.ask(self.make(max_tool_rounds=2))
        self.assertEqual(reply, "So far: found src/, nothing changed yet.")
        self.assertIn("So far: found src/", "".join(self.deltas))
        self.assertEqual(new[-1], {"role": "assistant", "content": reply})
        # the wrap-up call must not offer tools
        self.assertNotIn("tools", self.fake.requests[-1])
        self.assertIn("Do not call any tools", self.fake.requests[-1]["messages"][-1]["content"])

    def test_wrap_up_falls_back_to_limit_reply_on_error(self):
        self.fake.script = [tool_reply("list_dir", {"path": "."}), error_reply(500, "boom")]
        reply, _ = self.ask(self.make(max_tool_rounds=1))
        self.assertEqual(reply, A.LIMIT_REPLY)

    def test_chunked_read_demands_a_note(self):
        path = os.path.join(self.d, "big.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n" * 400)
        agent = self.make()
        result = agent._read_guard({"path": "big.py", "start_line": 1, "end_line": 100},
                                   f"[big.py - lines 1-100 of 400]\n1: x")
        self.assertIn("call remember now", result)
        self.assertIn("lines=1-100", result)

    def test_small_file_read_gets_no_note_demand(self):
        result = self.make()._read_guard({"path": "s.py", "start_line": 1},
                                         "[s.py - lines 1-5 of 5]\n1: x")
        self.assertNotIn("remember", result)

    def test_overlapping_reread_is_rejected(self):
        agent = self.make()
        first = agent._read_guard({"path": "big.py", "start_line": 1, "end_line": 100},
                                  "[big.py - lines 1-100 of 400]\n1: x")
        self.assertIn("call remember now", first)
        second = agent._read_guard({"path": "big.py", "start_line": 70, "end_line": 170},
                                   "[big.py - lines 70-170 of 400]\n70: x")
        self.assertIn("You already read lines 1-100", second)
        self.assertIn("Ranges already read this turn: 1-100", second)

    def test_distinct_chunks_are_not_rejected(self):
        agent = self.make()
        agent._read_guard({"path": "big.py", "start_line": 1, "end_line": 100},
                          "[big.py - lines 1-100 of 400]\n1: x")
        second = agent._read_guard({"path": "big.py", "start_line": 101, "end_line": 200},
                                   "[big.py - lines 101-200 of 400]\n101: x")
        self.assertIn("lines 101-200", second)
        self.assertNotIn("already read", second)

    def test_repeated_read_past_end_is_shut_down(self):
        agent = self.make()
        first = agent._read_guard({"path": "s.py", "start_line": 900}, "File has only 970 lines.")
        self.assertNotIn("Stop guessing", first)
        second = agent._read_guard({"path": "s.py", "start_line": 1200}, "File has only 970 lines.")
        self.assertIn("Stop guessing", second)

    def test_empty_reply_gets_a_fallback(self):
        self.fake.script = [text_reply("")]
        reply, new = self.ask(self.make())
        self.assertEqual(reply, A.EMPTY_REPLY)
        self.assertEqual("".join(self.deltas), A.EMPTY_REPLY)
        self.assertEqual(new[-1]["content"], A.EMPTY_REPLY)

    def test_writes_disabled_flag_reaches_tools(self):
        self.write("a.txt", "old")
        self.fake.script = [
            tool_reply("edit_file", {"path": "a.txt", "old_text": "old", "new_text": "new"}),
            text_reply("ok"),
        ]
        agent = A.Agent({"model": "fake", "ollama_url": self.fake.url, "workdir": self.d},
                        allow_writes=False)
        _, new = agent.chat([{"role": "user", "content": "x"}])
        self.assertEqual(new[1]["content"], T.WRITES_DISABLED)
        with open(os.path.join(self.d, "a.txt")) as fh:
            self.assertEqual(fh.read(), "old")

    # ---- errors
    def test_model_not_found(self):
        self.fake.script = [error_reply(404, {"error": 'model "fake" not found'})]
        with self.assertRaises(A.AgentError) as cm:
            self.ask(self.make())
        self.assertIn("ollama pull fake", str(cm.exception))

    def test_model_without_tool_support(self):
        self.fake.script = [error_reply(400, {"error": "registry.ollama.ai/library/fake does not support tools"})]
        with self.assertRaises(A.AgentError) as cm:
            self.ask(self.make())
        self.assertIn("does not support tool calling", str(cm.exception))

    def test_other_http_error_is_an_agent_error_not_a_crash(self):
        self.fake.script = [error_reply(500, {"error": "llama runner crashed"})]
        with self.assertRaises(A.AgentError) as cm:
            self.ask(self.make())
        self.assertIn("500", str(cm.exception))
        self.assertIn("llama runner crashed", str(cm.exception))

    def test_error_inside_stream(self):
        self.fake.script = [raw_chunks({"error": "out of memory"})]
        with self.assertRaises(A.AgentError) as cm:
            self.ask(self.make())
        self.assertIn("out of memory", str(cm.exception))

    def test_ollama_not_running(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        agent = A.Agent({"model": "fake", "ollama_url": f"http://127.0.0.1:{port}", "workdir": self.d})
        with self.assertRaises(A.AgentError) as cm:
            agent.chat([{"role": "user", "content": "x"}])
        self.assertIn("Could not reach Ollama", str(cm.exception))

    # ---- context fitting
    def test_fit_leaves_small_conversations_alone(self):
        agent = self.make()
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "hello"}]
        self.assertEqual(agent._fit(msgs), msgs)

    def test_fit_shortens_old_tool_outputs_first(self):
        agent = self.make(num_ctx=8192)
        msgs = [{"role": "system", "content": "s"}]
        for i in range(3):
            msgs += [
                {"role": "user", "content": f"q{i}"},
                {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_file", "arguments": {}}}]},
                {"role": "tool", "tool_name": "read_file", "content": "X" * 6000},
                {"role": "assistant", "content": f"a{i}"},
            ]
        msgs.append({"role": "user", "content": "latest"})
        fitted = agent._fit(msgs)
        tools = [m["content"] for m in fitted if m["role"] == "tool"]
        self.assertLess(len(tools[0]), 400)          # oldest shortened
        self.assertEqual(len(tools[-1]), 6000)       # newest untouched once it fits
        self.assertEqual(len(fitted), len(msgs))     # nothing dropped yet
        self.assertEqual(len(msgs[3]["content"]), 6000)  # caller's own list is not mutated

    def test_fit_drops_oldest_turns_and_keeps_structure(self):
        agent = self.make(num_ctx=8192)
        msgs = [{"role": "system", "content": "system prompt"}]
        for i in range(12):
            msgs += [{"role": "user", "content": f"question {i}"},
                     {"role": "assistant", "content": "A" * 3000}]
        msgs.append({"role": "user", "content": "the latest question"})
        fitted = agent._fit(msgs)
        self.assertEqual(fitted[0]["content"], "system prompt")
        self.assertEqual(fitted[1]["role"], "user")              # never starts mid-turn
        self.assertEqual(fitted[-1]["content"], "the latest question")
        self.assertLess(len(fitted), len(msgs))
        self.assertLessEqual(sum(A._size(m) for m in fitted), agent.budget_chars)

    def test_fit_never_starts_with_an_orphan_tool_message(self):
        agent = self.make(num_ctx=8192)
        msgs = [{"role": "system", "content": "s"},
                {"role": "user", "content": "q0"},
                {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": {}}}]},
                {"role": "tool", "tool_name": "x", "content": "t" * 200},
                {"role": "assistant", "content": "B" * 20000},
                {"role": "user", "content": "q1"}]
        fitted = agent._fit(msgs)
        self.assertEqual([m["role"] for m in fitted], ["system", "user"])

    def test_oversized_history_still_produces_a_valid_request(self):
        self.fake.script = [text_reply("summary of old turns"), text_reply("fine")]
        agent = self.make()
        history = []
        for i in range(30):
            history += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": "Z" * 2500}]
        history.append({"role": "user", "content": "final"})
        orig_len = len(history)
        agent.chat(history)
        self.assertEqual(len(self.fake.requests), 2)  # summarizer first, then the real call
        sent = self.fake.requests[1]["messages"]
        self.assertLess(len(sent), orig_len + 1)
        self.assertEqual(sent[-1]["content"], "final")
        self.assertTrue(any(A.SUMMARY_TAG in m.get("content", "") for m in sent))

    # ---- parser unit tests
    def test_parse_text_tool_calls_variants(self):
        names = {"read_file", "list_dir"}
        calls, rest = A.parse_text_tool_calls('hello <tool_call>{"name":"read_file","arguments":{"path":"a"}}</tool_call>', names)
        self.assertEqual(calls[0]["function"]["name"], "read_file")
        self.assertEqual(rest, "hello")
        calls, _ = A.parse_text_tool_calls('[{"name":"list_dir","arguments":{}},{"name":"read_file","arguments":{"path":"a"}}]', names)
        self.assertEqual(len(calls), 2)
        calls, _ = A.parse_text_tool_calls('<tool_call>{"name":"read_file","arguments":{"path":"a"}}', names)  # unterminated
        self.assertEqual(len(calls), 1)
        self.assertEqual(A.parse_text_tool_calls("just words", names), ([], "just words"))
        self.assertEqual(A.parse_text_tool_calls("{broken json", names), ([], "{broken json"))

    def test_rules_file_is_loaded_into_system_prompt(self):
        agent = self.make()
        self.assertIn("CODING RULES", agent.system_prompt)
        self.assertIn("edit_file", agent.system_prompt)  # from section E of RULES.md

    def test_rules_can_be_disabled_and_missing_files_are_ignored(self):
        self.assertIs(A.load_rules({"rules_file": ""}), "")
        self.assertIs(A.load_rules({"rules_file": "no-such-file.md"}), "")
        self.assertEqual(A.build_system_prompt("/tmp", ""), A.build_system_prompt("/tmp"))
        agent = self.make(rules_file="")
        self.assertNotIn("CODING RULES", agent.system_prompt)

    def test_huge_rules_are_truncated(self):
        with mock.patch.object(A, "RULES_MAX_CHARS", 100):
            text = A.load_rules({"rules_file": "RULES.md"})
        self.assertLessEqual(len(text), 100)
        self.assertIn("rules truncated", text)

    def test_note_examples_are_loaded_into_system_prompt(self):
        agent = self.make()
        self.assertIn("NOTE EXAMPLES", agent.system_prompt)
        self.assertIn("Bad notes", agent.system_prompt)

    def test_note_examples_can_be_disabled_and_missing_files_are_ignored(self):
        self.assertIs(A.load_note_examples({"note_examples_file": ""}), "")
        self.assertIs(A.load_note_examples({"note_examples_file": "no-such.md"}), "")
        agent = self.make(note_examples_file="")
        self.assertNotIn("NOTE EXAMPLES", agent.system_prompt)

    def test_huge_note_examples_are_truncated(self):
        with mock.patch.object(A, "NOTE_EXAMPLES_MAX_CHARS", 100):
            text = A.load_note_examples({"note_examples_file": "NOTE_EXAMPLES.md"})
        self.assertLessEqual(len(text), 130)
        self.assertIn("examples truncated", text)

    def test_note_examples_are_labelled_as_teaching_material(self):
        agent = self.make()
        self.assertIn("invented, not from the user's project", agent.system_prompt)

    def test_system_prompt_marks_own_code_as_not_project_files(self):
        agent = self.make()
        self.assertIn("not part of the user's project", agent.system_prompt)
        self.assertIn("agent.py", agent.system_prompt)

    def test_ensure_workspace_moves_legacy_folders(self):
        with tempfile.TemporaryDirectory() as prog:
            for name in ("memory", "uploads", ".mini-coder"):
                os.makedirs(os.path.join(prog, name))
            with open(os.path.join(prog, "memory", "NOTES.md"), "w") as fh:
                fh.write("- old note")
            cfg = {"workdir": os.path.join(prog, "workspace")}
            A.ensure_workspace(cfg, program_dir=prog)
            self.assertTrue(os.path.isfile(os.path.join(prog, "workspace", "memory", "NOTES.md")))
            self.assertTrue(os.path.isdir(os.path.join(prog, "workspace", "uploads")))
            self.assertFalse(os.path.exists(os.path.join(prog, "memory")))

    def test_ensure_workspace_never_clobbers_existing_data(self):
        with tempfile.TemporaryDirectory() as prog:
            os.makedirs(os.path.join(prog, "memory"))
            with open(os.path.join(prog, "memory", "NOTES.md"), "w") as fh:
                fh.write("- program note")
            ws = os.path.join(prog, "workspace")
            os.makedirs(os.path.join(ws, "memory"))
            with open(os.path.join(ws, "memory", "NOTES.md"), "w") as fh:
                fh.write("- workspace note")
            A.ensure_workspace({"workdir": ws}, program_dir=prog)
            with open(os.path.join(ws, "memory", "NOTES.md")) as fh:
                self.assertIn("workspace note", fh.read())
            self.assertTrue(os.path.isfile(os.path.join(prog, "memory", "NOTES.md")))

    def test_ensure_workspace_leaves_external_projects_alone(self):
        with tempfile.TemporaryDirectory() as prog, tempfile.TemporaryDirectory() as proj:
            os.makedirs(os.path.join(prog, "memory"))
            A.ensure_workspace({"workdir": proj}, program_dir=prog)
            self.assertTrue(os.path.isdir(os.path.join(prog, "memory")))
            self.assertFalse(os.path.exists(os.path.join(proj, "memory")))

    def test_ensure_workspace_noop_when_agent_works_in_own_folder(self):
        with tempfile.TemporaryDirectory() as prog:
            A.ensure_workspace({"workdir": prog}, program_dir=prog)
            self.assertFalse(os.path.exists(os.path.join(prog, "workspace")))

    def compacting_agent(self, extra=4500, **cfg):
        """An agent whose budget leaves only `extra` chars of room beyond its own system prompt."""
        probe = self.make(num_ctx=16384, **cfg)
        sys_size = A._size({"content": probe.system_prompt})
        schema = 16384 * 3 - 3600 - probe.budget_chars
        return self.make(num_ctx=max(1, (sys_size + extra + 3600 + schema + 2) // 3), **cfg)

    def test_compaction_replaces_old_turns_with_a_model_summary(self):
        filler = "x" * 3000
        history = [{"role": "user", "content": "first question " + filler},
                   {"role": "assistant", "content": "first answer " + filler},
                   {"role": "user", "content": "what did I just say?"}]
        self.fake.script = [text_reply("User asked a first question about x."),
                            text_reply("You asked: what did I just say?")]
        agent = self.compacting_agent()
        reply, new = agent.chat(history)
        # first request was the summarizer (no tools), second was the real call
        self.assertNotIn("tools", self.fake.requests[0])
        self.assertIn("compress", self.fake.requests[0]["messages"][0]["content"])
        real_msgs = self.fake.requests[1]["messages"]
        summary_msgs = [m for m in real_msgs if A.SUMMARY_TAG in m.get("content", "")]
        self.assertEqual(len(summary_msgs), 1)
        self.assertIn("User asked a first question", summary_msgs[0]["content"])
        self.assertIn("what did I just say?", real_msgs[-1]["content"])
        self.assertEqual(reply, "You asked: what did I just say?")
        self.assertEqual(history[0]["content"].splitlines()[0], A.SUMMARY_TAG)
        self.assertEqual(history[-1]["content"], "what did I just say?")

    def test_compaction_keeps_recent_turns_whole(self):
        # regression: the keep-loop used to be inverted and kept ONLY the newest message
        history = []
        for i in range(30):
            history += [{"role": "user", "content": f"question {i} " + "q" * 400},
                        {"role": "assistant", "content": f"answer {i} " + "a" * 400}]
        history.append({"role": "user", "content": "newest"})
        agent = self.compacting_agent(extra=20000)
        agent._summarize = lambda dropped: "SUMMARY"
        agent._compact_history(history)
        texts = [m["content"] for m in history]
        self.assertTrue(texts[0].startswith(A.SUMMARY_TAG))
        self.assertGreater(len(history), 4)                       # recent turns survived
        self.assertTrue(any(t.startswith("answer 29") for t in texts))
        self.assertFalse(any(t.startswith("question 0") for t in texts))
        self.assertEqual(history[1]["role"], "user")              # never starts mid-exchange
        self.assertEqual(texts[-1], "newest")

    def test_old_tool_outputs_are_shortened_before_any_summary_call(self):
        history = [{"role": "user", "content": "look"}]
        for _ in range(3):
            history += [{"role": "assistant", "content": "", "tool_calls": [
                            {"function": {"name": "read_file", "arguments": {"path": "a"}}}]},
                        {"role": "tool", "tool_name": "read_file", "content": "z" * 3900}]
        history += [{"role": "assistant", "content": "done"}, {"role": "user", "content": "next"}]
        agent = self.compacting_agent(extra=9000)
        calls = []
        agent._summarize = lambda d: calls.append(d) or "S"
        agent._compact_history(history)
        self.assertEqual(calls, [])                               # shrinking was enough
        self.assertTrue(all(len(m["content"]) < 400 for m in history if m["role"] == "tool"))

    def test_compaction_falls_back_when_summarizer_fails(self):
        filler = "x" * 3000
        self.fake.script = [error_reply(500, {"error": "boom"}), text_reply("ok")]
        history = [{"role": "user", "content": "old " + filler},
                   {"role": "assistant", "content": "old answer " + filler},
                   {"role": "user", "content": "current question " + filler}]
        agent = self.compacting_agent()
        reply, _ = agent.chat(history)
        self.assertEqual(reply, "ok")
        # a failed summary must NOT erase stored history (the prompt is still trimmed per call)
        self.assertTrue(history[0]["content"].startswith("old "))
        self.assertEqual(len(history), 3)

    def test_history_far_beyond_budget_is_trimmed_even_if_summary_fails(self):
        history = []
        for i in range(30):
            history += [{"role": "user", "content": f"q{i} " + "x" * 3000},
                        {"role": "assistant", "content": "a" * 3000}]
        history.append({"role": "user", "content": "now"})
        agent = self.compacting_agent(extra=4500)
        agent._summarize = lambda d: ""
        agent._compact_history(history)
        self.assertIn("details are lost", history[0]["content"])
        self.assertEqual(history[-1]["content"], "now")

    def test_long_term_notes_are_placed_in_the_system_prompt(self):
        os.makedirs(os.path.join(self.d, "memory"))
        with open(os.path.join(self.d, "memory", "NOTES.md"), "w", encoding="utf-8") as fh:
            fh.write("- [2026-01-01 10:00] user prefers tabs\n")
        self.assertIn("user prefers tabs", self.make().system_prompt)
        self.assertNotIn("user prefers tabs", self.make(memory_prompt_chars=0).system_prompt)

    def test_small_history_is_never_compacted(self):
        agent = self.make(num_ctx=16384)
        history = [{"role": "user", "content": "hi"}]
        self.fake.script = [text_reply("hello")]
        agent.chat(history)
        self.assertEqual(len(history), 1)  # only the returned messages would be added by the caller
        self.assertNotIn("compress", self.fake.requests[0]["messages"][0]["content"])

    def test_load_config_merges_defaults(self):
        path = os.path.join(self.d, "c.json")
        with open(path, "w") as fh:
            fh.write('{"model": "x"}')
        cfg = A.load_config(path)
        self.assertEqual(cfg["model"], "x")
        self.assertEqual(cfg["num_ctx"], 16384)

    def test_shipped_config_is_valid(self):
        cfg = A.load_config(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config.json"))
        self.assertEqual(cfg["keep_alive"], "30m")
        self.assertTrue(cfg["restrict_writes_to_workdir"])
        self.assertIn("rm -rf /", cfg["blocked_commands"])


if __name__ == "__main__":
    unittest.main()
