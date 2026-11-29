# NOTE EXAMPLES — how to write remember notes

Notes are your future self's only memory. A good note is dense, self-contained,
and easy to find later by the words of a task. A bad note wastes a memory slot
and misleads you.

## Good section notes (studying a long file in chunks — one per chunk, always with topic + lines)
- [src/app.js · lines 1-120] Boot: initRouter() runs first; config read from window.APP_CONFIG; no DOM access before DOMContentLoaded.
- [uploads/index.html · lines 201-320] Math exercises: rows rendered from DATA array by renderQuiz(); answers checked in checkMath(); ids ao-q, ao-opts; wrong answers get the .ao-shake class.
- [server.py · lines 88-130] Uploads: _save_attachments() sanitizes names, stamps timestamps, inlines files under 4000 chars into the message; bigger files return the path and line count instead.
- [styles.css · lines 40-90] All colors come from CSS variables in :root (--bg, --accent, --muted); never hardcode hex values in component rules.
- [java/Grader.java · lines 55-99] Grade parsing: parseGrade() accepts A-F plus +/-; throws IllegalArgumentException on null; scores map via GRADE_POINTS.

## Good general notes
- [preferences] User wants concise answers, no preamble, and dark theme in any UI work.
- [decisions] Chose Flask over FastAPI: fewer dependencies, CPU-only machine, SSE is enough for streaming.
- [gotcha] Ollama unloads the model after keep_alive expires; a long pause means the next reply reloads it — slow first token, not a crash.
- [environment] Windows 11, Python 3.12, project lives in C:\mini-coder; tests run with .venv\Scripts\python -m unittest discover -s tests.
- [user's friend] Prefers numbered EDIT blocks with exact "Find this" text when changes must be applied by hand.

## Bad notes (do NOT write like this)
- "Read some of index.html" — vague; no topic, no lines, nothing recoverable later.
- "The file is long" — states the obvious, records no knowledge.
- "I looked at the CSS" — logs activity, not what was learned.
- [uploads/index.html · lines 1-950] "It's a website with lots of features" — one blob note for a whole file defeats the point; every chunk gets its own note.
- "Fixed the bug" — no cause, no file, no line; the fix can't be reused or trusted.
- "Will ask the user for the file if needed" — defers work instead of recording facts.
- "todo: stuff" — meaningless keywords; a task search can never match it.
