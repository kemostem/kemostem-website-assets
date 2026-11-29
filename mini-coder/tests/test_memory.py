"""Tests for the remember/recall memory system."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools  # noqa: E402


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ctx = tools.ToolContext(workdir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _remember(self, note, topic="", lines=""):
        return tools._remember(self.ctx, note, topic=topic, lines=lines)

    def test_section_note_renders_with_read_hint(self):
        self._remember("Boot: initRouter() runs first.", topic="src/app.js", lines="1-120")
        out = tools._recall(self.ctx, topic="src/app.js")
        self.assertIn("src/app.js", out)
        self.assertIn("lines 1-120", out)
        self.assertIn("initRouter", out)
        self.assertIn("read_file src/app.js start_line=1 end_line=120", out)

    def test_topic_mode_orders_sections_by_line(self):
        self._remember("Second chunk.", topic="a.py", lines="200-300")
        self._remember("First chunk.", topic="a.py", lines="1-100")
        out = tools._recall(self.ctx, topic="a.py")
        self.assertLess(out.index("1-100"), out.index("200-300"))

    def test_topic_mode_excludes_other_files(self):
        self._remember("Only in a.", topic="a.py", lines="1-10")
        self._remember("Only in b.", topic="b.py", lines="1-10")
        out = tools._recall(self.ctx, topic="a.py")
        self.assertIn("Only in a", out)
        self.assertNotIn("Only in b", out)

    def test_topic_mode_matches_basename(self):
        self._remember("Thing.", topic="src/deep/app.py", lines="5-9")
        out = tools._recall(self.ctx, topic="app.py")
        self.assertIn("Thing", out)

    def test_topic_mode_empty_result(self):
        self._remember("Unrelated fact.", topic="other.py", lines="1-5")
        out = tools._recall(self.ctx, topic="nope.py")
        self.assertIn("no notes", out.lower())

    def test_query_topic_beats_body(self):
        self._remember("This note mentions config deep in the body.",
                       topic="unrelated.py", lines="1-10")
        self._remember("Config loader lives here.",
                       topic="config.py", lines="1-20")
        out = tools._recall(self.ctx, query="config")
        self.assertLess(out.index("config.py"), out.index("unrelated.py"))

    def test_path_query_ranks_that_file_first(self):
        self._remember("Handler for /login.", topic="src/auth.py", lines="10-50")
        self._remember("Session store.", topic="src/session.py", lines="1-30")
        out = tools._recall(self.ctx, query="src/auth.py")
        self.assertLess(out.index("src/auth.py"), out.index("src/session.py"))

    def test_duplicate_note_skipped(self):
        self._remember("Same.", topic="x.py", lines="1-5")
        r2 = self._remember("Same.", topic="x.py", lines="1-5")
        self.assertIn("Already remembered", r2)

    def test_recent_notes_strips_timestamps(self):
        self._remember("A fact.", topic="t")
        out = tools.recent_notes(self.tmp.name, 2000)
        self.assertIn("A fact.", out)
        self.assertNotIn("[20", out)

    def test_general_note_has_no_read_hint(self):
        self._remember("User prefers concise answers.", topic="preferences")
        out = tools._recall(self.ctx, topic="preferences")
        self.assertIn("preferences", out)
        self.assertNotIn("read_file", out)

    def test_long_note_is_truncated_with_marker(self):
        reply = self._remember("x" * 2000, topic="big.py", lines="1-5")
        self.assertIn("truncated", reply)
        stored = tools._read_notes(self.ctx)
        self.assertIn("…", stored[-1])

    def test_stale_notes_warn_when_file_shrank(self):
        path = os.path.join(self.tmp.name, "app.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n" * 970)
        self._remember("Old section.", topic="app.py", lines="800-1157")
        out = tools._recall(self.ctx, topic="app.py")
        self.assertIn("file now has 970 lines", out)
        self.assertIn("Warning", out)
        self.assertIn("1157", out)

    def test_fresh_notes_do_not_warn(self):
        path = os.path.join(self.tmp.name, "app.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n" * 300)
        self._remember("Current section.", topic="app.py", lines="101-200")
        out = tools._recall(self.ctx, topic="app.py")
        self.assertIn("file now has 300 lines", out)
        self.assertNotIn("Warning", out)

    def test_topic_recall_without_file_on_disk_does_not_warn(self):
        self._remember("Orphan note.", topic="gone.py", lines="1-50")
        out = tools._recall(self.ctx, topic="gone.py")
        self.assertIn("Orphan note", out)
        self.assertNotIn("Warning", out)
        self.assertNotIn("file now has", out)


if __name__ == "__main__":
    unittest.main()
