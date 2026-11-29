import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import tools as T  # noqa: E402


def ctx_for(d, **kw):
    return T.ToolContext(workdir=d, **kw)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text, **kw):
        p = os.path.join(self.d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", **kw) as fh:
            fh.write(text)
        return p

    def read(self, name):
        with open(os.path.join(self.d, name), encoding="utf-8", newline="") as fh:
            return fh.read()

    # ---- long-term memory
    def test_remember_writes_note_and_recall_reads_it_back(self):
        out = T.dispatch("remember", {"note": "User prefers dark theme."}, ctx_for(self.d))
        self.assertIn("Remembered", out)
        self.assertTrue(os.path.isfile(os.path.join(self.d, "memory", "NOTES.md")))
        out = T.dispatch("remember", {"note": "API rate limit is 10/s."}, ctx_for(self.d))
        notes = T.dispatch("recall", {}, ctx_for(self.d))
        self.assertIn("dark theme", notes)
        self.assertIn("rate limit", notes)

    def test_recall_filters_by_query(self):
        T.dispatch("remember", {"note": "dark theme preferred"}, ctx_for(self.d))
        T.dispatch("remember", {"note": "api rate limit 10/s"}, ctx_for(self.d))
        self.assertIn("rate limit", T.dispatch("recall", {"query": "rate limit"}, ctx_for(self.d)))
        self.assertNotIn("dark theme", T.dispatch("recall", {"query": "rate limit"}, ctx_for(self.d)))
        self.assertIn("no memory notes match", T.dispatch("recall", {"query": "zzz"}, ctx_for(self.d)))
        self.assertEqual(T.dispatch("recall", {}, T.ToolContext(workdir=os.path.join(self.d, "empty"))),
                         "(memory is empty)")

    def test_remember_section_notes_store_topic_and_range(self):
        T.dispatch("remember", {"note": "Table rows render from DATA array; id ao-tbl",
                                "topic": "uploads/index.html", "lines": "120-240"},
                   ctx_for(self.d))
        T.dispatch("remember", {"note": "Uses maven; run mvn test", "topic": "java build"},
                   ctx_for(self.d))
        raw = self.read(os.path.join("memory", "NOTES.md"))
        self.assertIn("[uploads/index.html · lines 120-240]", raw)
        self.assertIn("[java build]", raw)
        out = T.dispatch("recall", {"query": "index.html table"}, ctx_for(self.d))
        self.assertIn("lines 120-240", out)
        self.assertIn("read_file uploads/index.html start_line=120 end_line=240", out)
        self.assertIn("Uses maven", T.dispatch("recall", {"query": "java build"}, ctx_for(self.d)))

    def test_recall_ranks_topic_match_above_body_only(self):
        T.dispatch("remember", {"note": "mentions java once in passing"}, ctx_for(self.d))
        T.dispatch("remember", {"note": "compiled with javac, jar output in build/",
                                "topic": "java build"}, ctx_for(self.d))
        out = T.dispatch("recall", {"query": "java"}, ctx_for(self.d))
        self.assertLess(out.index("java build"), out.index("mentions java"))

    def test_remember_ignores_invalid_line_range(self):
        out = T.dispatch("remember", {"note": "plain note here", "lines": "abc"}, ctx_for(self.d))
        self.assertIn("Remembered", out)
        out = T.dispatch("remember", {"note": "reversed range", "lines": "300-100"}, ctx_for(self.d))
        self.assertIn("Remembered", out)
        raw = self.read(os.path.join("memory", "NOTES.md"))
        self.assertNotIn("lines", raw.replace("reversed range", ""))

    def test_old_flat_notes_still_recall(self):
        self.write(os.path.join("memory", "NOTES.md"),
                   "- [2026-11-29 07:31] old flat note about port 8004\n")
        out = T.dispatch("recall", {"query": "port 8004"}, ctx_for(self.d))
        self.assertIn("old flat note about port 8004", out)
        self.assertIn("- ", out)   # rendered without a topic prefix

    def test_recall_groups_same_topic_notes_together(self):
        for i, (start, end) in enumerate([("1", "100"), ("101", "200"), ("201", "300")]):
            T.dispatch("remember", {"note": f"section {i} of the ui file: widget {i}",
                                    "topic": "ui.js", "lines": f"{start}-{end}"},
                       ctx_for(self.d))
        out = T.dispatch("recall", {"query": "ui widget"}, ctx_for(self.d))
        lines = [l for l in out.split("\n") if l.startswith("ui.js")]
        self.assertEqual(3, len(lines))

    def test_remember_skips_exact_duplicates(self):
        T.dispatch("remember", {"note": "Use port 8080"}, ctx_for(self.d))
        self.assertIn("Already remembered", T.dispatch("remember", {"note": "use PORT 8080"}, ctx_for(self.d)))
        with open(os.path.join(self.d, "memory", "NOTES.md"), encoding="utf-8") as fh:
            self.assertEqual(len(fh.readlines()), 1)

    def test_recall_finds_the_specific_note_among_hundreds(self):
        # regression: any-word matching + 'last 300' + clipping used to lose the exact match
        os.makedirs(os.path.join(self.d, "memory"))
        with open(os.path.join(self.d, "memory", "NOTES.md"), "w", encoding="utf-8") as fh:
            for i in range(400):
                fh.write(f"- [2026-11-02 10:00] note {i}: project uses port {8000 + i} and the cache layer\n")
        out = T.dispatch("recall", {"query": "how do I find the port 8004"}, ctx_for(self.d))
        self.assertIn("port 8004 ", out)
        self.assertLess(len(out), T.MAX_OUTPUT + 50)
        self.assertEqual(out.splitlines()[1].count("8004"), 1)    # best match is listed first
        every = T.dispatch("recall", {}, ctx_for(self.d))
        self.assertIn("note 399", every)                           # newest notes, not a clipped middle
        self.assertIn("400 notes total", every)

    def test_recall_ignores_filler_and_matches_plurals_and_short_words(self):
        T.dispatch("remember", {"note": "The UI uses dark theme"}, ctx_for(self.d))
        T.dispatch("remember", {"note": "tests run with unittest"}, ctx_for(self.d))
        self.assertIn("dark theme", T.dispatch("recall", {"query": "ui"}, ctx_for(self.d)))
        self.assertIn("unittest", T.dispatch("recall", {"query": "how do the test commands work"}, ctx_for(self.d)))

    def test_remember_is_never_empty_and_caps_line_length(self):
        self.assertEqual(T.dispatch("remember", {"note": "   "}, ctx_for(self.d)), "Nothing to remember.")
        T.dispatch("remember", {"note": "y" * 2000}, ctx_for(self.d))
        with open(os.path.join(self.d, "memory", "NOTES.md"), encoding="utf-8") as fh:
            line = fh.readline()
        self.assertLessEqual(len(line), T.MEMORY_LINE_MAX + 30)

    # ---- list_dir / search_code
    def test_list_dir_hides_noise_and_marks_dirs(self):
        os.makedirs(os.path.join(self.d, "node_modules"))
        os.makedirs(os.path.join(self.d, "src"))
        self.write("a.py", "x")
        out = T.dispatch("list_dir", {"path": "."}, ctx_for(self.d))
        self.assertIn("src/", out)
        self.assertIn("a.py", out)
        self.assertNotIn("node_modules/", out)
        self.assertIn("hidden", out)

    def test_search_code_sorted_and_skips_ignored(self):
        self.write("b.py", "needle here\n")
        self.write("a.py", "needle there\n")
        self.write("node_modules/x.js", "needle hidden\n")
        out = T.dispatch("search_code", {"pattern": "needle"}, ctx_for(self.d))
        lines = out.splitlines()
        self.assertEqual(lines[0].split(":")[0], "a.py")
        self.assertEqual(lines[1].split(":")[0], "b.py")
        self.assertNotIn("node_modules", out)
        self.assertIn("Invalid regex", T.dispatch("search_code", {"pattern": "("}, ctx_for(self.d)))

    # ---- read_file
    def test_read_file_header_and_continuation_hint(self):
        self.write("big.txt", "\n".join(f"line {i}" for i in range(1, 1001)))
        out = T.dispatch("read_file", {"path": "big.txt"}, ctx_for(self.d))
        self.assertTrue(out.startswith("[big.txt - lines 1-"))
        self.assertIn("of 1000]", out)
        self.assertIn("[more: continue with start_line=", out)
        tail = T.dispatch("read_file", {"path": "big.txt", "start_line": 990}, ctx_for(self.d))
        self.assertIn("1000: line 1000", tail)
        self.assertNotIn("[more:", tail)
        self.assertLessEqual(len(out), T.MAX_OUTPUT + 200)

    def test_read_file_errors(self):
        c = ctx_for(self.d)
        self.write("a.txt", "one\n")
        self.assertIn("No such file", T.dispatch("read_file", {"path": "nope"}, c))
        self.assertIn("integers", T.dispatch("read_file", {"path": "a.txt", "start_line": "abc"}, c))
        self.assertIn("only 1 lines", T.dispatch("read_file", {"path": "a.txt", "start_line": 5}, c))
        self.write("empty.txt", "")
        self.assertEqual(T.dispatch("read_file", {"path": "empty.txt"}, c), "(empty file)")
        self.write("pic.png", "x")
        self.assertIn("Binary", T.dispatch("read_file", {"path": "pic.png"}, c))

    # ---- edit_file
    def test_edit_file_success(self):
        self.write("f.py", "def a():\n    return 1\n")
        out = T.dispatch("edit_file", {"path": "f.py", "old_text": "return 1", "new_text": "return 2"},
                         ctx_for(self.d))
        self.assertIn("Edited", out)
        self.assertEqual(self.read("f.py"), "def a():\n    return 2\n")

    def test_edit_file_not_found_and_ambiguous(self):
        self.write("f.py", "x = 1\nx = 1\n")
        c = ctx_for(self.d)
        self.assertIn("not found", T.dispatch(
            "edit_file", {"path": "f.py", "old_text": "zzz", "new_text": "y"}, c))
        self.assertIn("matches 2 places", T.dispatch(
            "edit_file", {"path": "f.py", "old_text": "x = 1", "new_text": "y"}, c))
        self.assertEqual(self.read("f.py"), "x = 1\nx = 1\n")

    def test_edit_file_permission_denied_and_disabled(self):
        self.write("f.txt", "hello")
        args = {"path": "f.txt", "old_text": "hello", "new_text": "bye"}
        self.assertEqual(T.dispatch("edit_file", args, ctx_for(self.d, ask_permission=lambda _: False)),
                         "Denied by user.")
        self.assertEqual(T.dispatch("edit_file", args, ctx_for(self.d, allow_writes=False)),
                         T.WRITES_DISABLED)
        self.assertEqual(self.read("f.txt"), "hello")

    def test_edit_file_keeps_crlf(self):
        self.write("w.txt", "a\r\nb\r\nc\r\n", newline="")
        T.dispatch("edit_file", {"path": "w.txt", "old_text": "a\nb", "new_text": "A\nB"}, ctx_for(self.d))
        self.assertEqual(self.read("w.txt"), "A\r\nB\r\nc\r\n")

    def test_edit_file_refuses_outside_workdir(self):
        outside = tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt")
        outside.write("secret")
        outside.close()
        try:
            out = T.dispatch("edit_file", {"path": outside.name, "old_text": "secret", "new_text": "x"},
                             ctx_for(self.d))
            self.assertIn("outside the working directory", out)
            with open(outside.name) as fh:
                self.assertEqual(fh.read(), "secret")
        finally:
            os.unlink(outside.name)

    # ---- write_file
    def test_write_file_create_overwrite_guard(self):
        prompts = []
        c = ctx_for(self.d, ask_permission=lambda d: prompts.append(d) or True)
        T.dispatch("write_file", {"path": "sub/new.txt", "content": "hi"}, c)
        self.assertEqual(self.read("sub/new.txt"), "hi")
        T.dispatch("write_file", {"path": "sub/new.txt", "content": "yo"}, c)
        self.assertTrue(prompts[0].startswith("Create file"))
        self.assertTrue(prompts[1].startswith("Overwrite existing file"))
        self.assertIn("outside the working directory",
                      T.dispatch("write_file", {"path": "../escape.txt", "content": "x"}, c))
        self.assertFalse(os.path.exists(os.path.join(self.d, "..", "escape.txt")))
        self.assertEqual(T.dispatch("write_file", {"path": "q.txt", "content": "x"},
                                    ctx_for(self.d, allow_writes=False)), T.WRITES_DISABLED)

    def test_write_outside_allowed_when_not_restricted(self):
        with tempfile.TemporaryDirectory() as other:
            target = os.path.join(other, "ok.txt")
            out = T.dispatch("write_file", {"path": target, "content": "x"},
                             ctx_for(self.d, restrict_writes=False))
            self.assertIn("Wrote", out)
            self.assertTrue(os.path.exists(target))

    # ---- run_command
    def test_run_command_blocklist_handles_extra_spaces(self):
        c = ctx_for(self.d)
        self.assertIn("Blocked", T.dispatch("run_command", {"command": "rm   -rf    /"}, c))
        self.assertIn("Blocked", T.dispatch("run_command", {"command": "sudo REBOOT"}, c))

    def test_run_command_runs_and_never_waits_for_stdin(self):
        c = ctx_for(self.d)
        out = T.dispatch("run_command", {"command": "echo hello"}, c)
        self.assertIn("exit code: 0", out)
        self.assertIn("hello", out)
        # a command that reads stdin must return immediately instead of hanging the terminal
        out = T.dispatch("run_command", {"command": "cat"}, c)
        self.assertIn("exit code: 0", out)

    def test_run_command_disabled_and_denied(self):
        self.assertIn("disabled", T.dispatch("run_command", {"command": "echo x"},
                                             ctx_for(self.d, allow_commands=False)))
        self.assertEqual(T.dispatch("run_command", {"command": "echo x"},
                                    ctx_for(self.d, ask_permission=lambda _: False)), "Denied by user.")

    def test_run_command_keeps_tail_of_long_output(self):
        out = T.dispatch("run_command",
                         {"command": "python3 -c \"print('A'*9000); print('FINAL-ERROR-LINE')\""},
                         ctx_for(self.d))
        self.assertIn("FINAL-ERROR-LINE", out)
        self.assertIn("omitted", out)
        self.assertLessEqual(len(out), T.MAX_OUTPUT + 100)

    # ---- helpers
    def test_clip_keeps_head_and_tail(self):
        text = "HEAD" + "x" * 10000 + "TAIL"
        clipped = T.clip(text, 1000)
        self.assertTrue(clipped.startswith("HEAD"))
        self.assertTrue(clipped.endswith("TAIL"))
        self.assertLess(len(clipped), 1100)
        self.assertEqual(T.clip("short", 1000), "short")

    def test_html_to_text(self):
        page = ("<html><head><title>t</title><style>p{}</style></head><body><script>evil()</script>"
                "<h1>Title</h1><p>Hello &amp; welcome</p><p>Second</p></body></html>")
        text = T._html_to_text(page)
        self.assertIn("Title", text)
        self.assertIn("Hello & welcome", text)
        self.assertNotIn("evil", text)
        self.assertNotIn("<", text)

    def test_dispatch_unknown_and_bad_args(self):
        c = ctx_for(self.d)
        self.assertIn("Unknown tool", T.dispatch("nope", {}, c))
        self.assertIn("Bad arguments", T.dispatch("read_file", {"wrong": 1}, c))
        self.assertIn("Bad arguments", T.dispatch("read_file", "not-a-dict", c))

    def test_every_schema_has_an_implementation(self):
        names = {s["function"]["name"] for s in T.schemas()}
        self.assertEqual(names, set(T.IMPLEMENTATIONS))
        self.assertTrue(T.READ_ONLY | T.MUTATING == names)


if __name__ == "__main__":
    unittest.main()
