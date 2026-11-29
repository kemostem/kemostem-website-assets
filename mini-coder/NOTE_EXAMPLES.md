# NOTE EXAMPLES — how to write remember notes

Notes are your future self's only memory. A good note is dense, self-contained,
and easy to find later by the words of a task.

## Making notes findable
- Always pass `topic` (the file path as typed) and `lines` for a file section.
- Include the exact names you would search for later: functions, classes, element
  ids, CSS class prefixes, config keys.
- Write for the task, not the file: "wrong answers get .ao-shake" is found by
  "fix wrong-answer feedback"; "looked at the CSS" is not.

## Good section notes (one per chunk, topic + lines always)
- [src/app.js · lines 1-120] Boot: initRouter() runs first; config read from window.APP_CONFIG; no DOM access before DOMContentLoaded.
- [uploads/index.html · lines 201-320] Math exercises: rows rendered from DATA by renderQuiz(); answers checked in checkMath(); ids ao-q, ao-opts; wrong answers get .ao-shake.
- [server.py · lines 88-130] Uploads: _save_attachments() sanitizes names, stamps timestamps, inlines files under 4000 chars into the message; bigger files return path + line count.
- [config/settings.py · lines 1-60] Settings: load_settings() reads config.json then env overrides; DEFAULTS holds model, num_ctx, temperature, keep_alive; bad values fall back silently.
- [tests/test_agent.py · lines 30-80] Each test builds a FakeOllama; script is a list of reply dicts popped per /api/chat call; text_reply() / tool_reply() build them.
- [java/Grader.java · lines 55-99] parseGrade() accepts A-F plus +/-; throws IllegalArgumentException on null; scores map via GRADE_POINTS.

## Good general notes
- [preferences] User wants concise answers, no preamble, and dark theme in any UI work.
- [decisions] Chose Flask over FastAPI: fewer dependencies, CPU-only machine, SSE is enough for streaming.
- [gotcha] Ollama unloads the model after keep_alive expires; a long pause means the next reply reloads it — slow first token, not a crash.
- [environment] Windows 11, Python 3.12, project lives in C:\mini-coder; tests run with .venv\Scripts\python -m unittest discover -s tests.
- [user's friend] Prefers numbered EDIT blocks with exact "Find this" text when changes must be applied by hand.

## Reading notes back
- recall(topic="path/to/file.py") returns every section note for that file in line
  order, with the exact read_file range — call it before opening a file.
- recall(query="task words") ranks notes by topic then body; topic words weigh most.

## Bad notes (do NOT write like these)
- "Read some of index.html" — vague; no topic, no lines, nothing recoverable later.
- "The file is long" — states the obvious, records no knowledge.
- "I looked at the CSS" — logs activity, not what was learned.
- [uploads/index.html · lines 1-950] "It's a website with lots of features" — one blob note for a whole file defeats the point; every chunk gets its own note.
- "Fixed the bug" — no cause, no file, no line; the fix can't be reused.
- "Will ask the user for the file if needed" — defers work instead of recording facts.
