"""Tool registry: the "hands" of the agent. The model calls these when it decides it needs to."""
import html as htmllib
import os
import re
import subprocess
import time

IGNORE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__",
    ".idea", ".vscode", "dist", "build", ".ollama", "site-packages",
}
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".tar", ".gz",
              ".exe", ".dll", ".so", ".dylib", ".bin", ".woff", ".mp3", ".mp4"}
DEFAULT_BLOCKED = ["rm -rf /", "mkfs", "dd if=", ":(){", "shutdown", "reboot"]

# Smaller outputs = fewer tokens for the model to read = faster turns on CPU.
MAX_OUTPUT = 4000
READ_CHAR_BUDGET = MAX_OUTPUT - 300
READ_MAX_LINES = 250
MAX_READ_BYTES = 2_000_000
MAX_FETCH_BYTES = 500_000

READ_ONLY = {"list_dir", "read_file", "search_code", "fetch_url", "recall"}
MUTATING = {"write_file", "edit_file", "run_command", "remember"}
WRITES_DISABLED = "File changes are disabled for this session."
MEMORY_DIRNAME = "memory"
MEMORY_FILENAME = "NOTES.md"
MEMORY_LINE_MAX = 500


class ToolContext:
    def __init__(self, workdir=".", ask_permission=None, allow_commands=True,
                 allow_writes=True, restrict_writes=True, blocked=None):
        self.workdir = os.path.abspath(workdir)
        self.ask_permission = ask_permission or (lambda _desc: True)
        self.allow_commands = allow_commands
        self.allow_writes = allow_writes
        self.restrict_writes = restrict_writes
        self.blocked = list(blocked or []) + DEFAULT_BLOCKED


SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "remember",
            "description": ("Save a durable fact, decision, or preference to long-term memory "
                            "(survives new conversations). Use for user preferences, project "
                            "decisions, and gotchas discovered the hard way. When studying a long "
                            "file in chunks, save ONE note per chunk: pass topic (the file path) "
                            "and lines (e.g. '120-240') plus a dense line about that section's "
                            "contents - never one vague note for a whole file."),
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string", "description": "One self-contained fact or decision."},
                    "topic": {"type": "string", "description": "Subject label, usually the file path (e.g. 'src/App.java') or an area ('java build')."},
                    "lines": {"type": "string", "description": "Line range the note covers, e.g. '120-240'. Use when the note is about part of a file."},
                },
                "required": ["note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall",
            "description": ("Search long-term memory notes by topic, best matches first. "
                            "Check this before substantive tasks so past decisions are respected. "
                            "File-section notes come back with the exact line range to read, so "
                            "you can read_file just that part instead of the whole file."),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to filter notes by (topic words match hardest); omit to read the newest notes."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List files and folders in a directory. Use this first to explore a project.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path, relative or absolute."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file with line numbers, optionally a line range. Use before editing a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "description": "1-based, optional."},
                    "end_line": {"type": "integer", "description": "1-based, inclusive, optional."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": ("Replace one exact piece of text in an existing file. old_text must match the "
                            "file exactly (including indentation) and appear exactly once. This is the "
                            "preferred way to change existing files. Asks the user for permission first."),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string", "description": "Exact text to replace; must be unique in the file."},
                    "new_text": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": ("Create a new file, or fully overwrite one. For small changes to an existing "
                            "file use edit_file instead. Asks the user for permission first."),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command (git, tests, pip, ls, ...) and return its output. Asks the user for permission first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Search files for a Python regular expression and return matching lines as path:line: text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path": {"type": "string", "description": "Directory to search, default '.'"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch a web page or API URL and return its text (docs, error lookups, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                },
                "required": ["url"],
            },
        },
    },
]


def schemas():
    return SCHEMAS


def clip(text, limit=MAX_OUTPUT):
    """Shorten text to `limit` chars, keeping the start and the end (errors are usually at the end)."""
    if len(text) <= limit:
        return text
    head = int(limit * 0.4)
    tail = limit - head
    omitted = len(text) - limit
    return text[:head] + f"\n... ({omitted} chars omitted) ...\n" + text[-tail:]


def _safe_path(ctx, path):
    return os.path.abspath(os.path.join(ctx.workdir, str(path)))


def _inside(root, path):
    root = os.path.realpath(root)
    path = os.path.realpath(path)
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:  # different drives on Windows
        return False


def _write_guard(ctx, full):
    if not ctx.allow_writes:
        return WRITES_DISABLED
    if ctx.restrict_writes and not _inside(ctx.workdir, full):
        return f"Refusing to write outside the working directory ({ctx.workdir})."
    return None


def _memory_path(ctx):
    return os.path.join(ctx.workdir, MEMORY_DIRNAME, MEMORY_FILENAME)


STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can", "had", "her", "was", "one",
    "our", "out", "has", "his", "how", "its", "who", "did", "get", "got", "let", "may", "new", "now",
    "see", "way", "what", "when", "where", "which", "why", "with", "that", "this", "these", "those",
    "from", "have", "into", "does", "should", "would", "could", "about", "there", "their", "then",
    "than", "them", "will", "your", "run", "use", "using", "please", "note", "notes", "remember",
}
RECALL_TOP = 12          # notes returned for a query
RECALL_RECENT = 40       # notes returned when no (useful) query is given


def _read_notes(ctx_or_workdir):
    workdir = getattr(ctx_or_workdir, "workdir", ctx_or_workdir)
    path = os.path.join(os.path.abspath(workdir), MEMORY_DIRNAME, MEMORY_FILENAME)
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        return [l.rstrip("\n") for l in fh if l.strip()]


def _note_text(line):
    """Strip the '- [timestamp] ' prefix so duplicates and matches ignore it."""
    return re.sub(r"^- \[[^\]]*\]\s*", "", line).strip()


NOTE_META_RE = re.compile(r"^\[([^\]]+)\]\s*(.*)$")
NOTE_LINES_RE = re.compile(r"^(.*?)\s*·\s*lines (\d+)-(\d+)$")


def _parse_note(line):
    """Split a stored note into (topic, start_line, end_line, text). Old flat notes
    have no topic and return ("", 0, 0, text)."""
    text = _note_text(line)
    m = NOTE_META_RE.match(text)
    if not m:
        return "", 0, 0, text
    meta, body = m.group(1).strip(), m.group(2).strip()
    lm = NOTE_LINES_RE.match(meta)
    if lm:
        return lm.group(1).strip(), int(lm.group(2)), int(lm.group(3)), body
    return meta, 0, 0, body


def _remember(ctx, note, topic="", lines=""):
    note = " ".join(str(note).split())
    if not note:
        return "Nothing to remember."
    topic = " ".join(str(topic or "").split())[:120]
    m = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", str(lines or "").strip())
    prefix = ""
    if m and int(m.group(2)) >= int(m.group(1)):
        prefix = f"[{topic or 'file'} · lines {m.group(1)}-{m.group(2)}] "
    elif topic:
        prefix = f"[{topic}] "
    note = note[:max(80, MEMORY_LINE_MAX - len(prefix))]
    if any(_note_text(l).lower() == (prefix + note).lower() for l in _read_notes(ctx)):
        return f"Already remembered: {note[:100]}"
    os.makedirs(os.path.join(ctx.workdir, MEMORY_DIRNAME), exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M")
    with open(_memory_path(ctx), "a", encoding="utf-8") as fh:
        fh.write(f"- [{stamp}] {prefix}{note}\n")
    return f"Remembered: {note[:100]}"


def _newest_within(lines, limit):
    """Newest lines that fit in `limit` chars, returned in original (oldest-first) order."""
    out, used = [], 0
    for line in reversed(lines):
        if out and used + len(line) + 1 > limit:
            break
        out.append(line[:limit])
        used += len(line) + 1
    return out[::-1]


def recent_notes(workdir, max_chars):
    """Newest notes (timestamps removed) that fit in max_chars, for the system prompt."""
    if max_chars <= 0:
        return ""
    try:
        lines = _read_notes(workdir)
    except OSError:
        return ""
    return "\n".join(_newest_within(["- " + _note_text(l) for l in lines], max_chars))


def _query_tokens(query):
    toks = []
    for t in re.split(r"\W+", str(query or "").lower()):
        if len(t) >= 2 and t not in STOPWORDS and t not in toks:
            toks.append(t)
    return toks


def _score(line, tokens):
    text = _note_text(line)
    words = re.findall(r"\w+", text.lower())
    m = NOTE_META_RE.match(text)
    meta_words = re.findall(r"\w+", m.group(1).lower()) if m else []
    score = 0
    for t in tokens:
        stem = t[:-1] if len(t) > 3 and t.endswith("s") else t
        if any(w.startswith(stem) or (len(w) > 3 and t.startswith(w)) for w in meta_words):
            score += 2
        if any(w.startswith(stem) or (len(w) > 3 and t.startswith(w)) for w in words):
            score += 1
    return score


def _render_note(line):
    """Human-readable note with a ready-to-use read_file hint for file sections."""
    topic, a, b, text = _parse_note(line)
    if a:
        return (f"{topic} (lines {a}-{b}): {text}\n"
                f"  -> read_file {topic} start_line={a} end_line={b}")
    if topic:
        return f"{topic}: {text}"
    return "- " + text


def _group_key(line):
    return _parse_note(line)[0] or "\uffff"


def _recall(ctx, query=""):
    lines = _read_notes(ctx)
    if not lines:
        return "(memory is empty)"
    tokens = _query_tokens(query)
    if tokens:
        scored = [(_score(l, tokens), i, l) for i, l in enumerate(lines)]
        hits = [x for x in scored if x[0] > 0]
        if not hits:
            return f"(no memory notes match {query!r})"
        hits.sort(key=lambda x: (-x[0], _group_key(x[2]), -x[1]))   # best first; same topic together
        top = [_render_note(l) for _, _, l in hits[:RECALL_TOP]]
        shown = _newest_within(top[::-1], MAX_OUTPUT - 120)[::-1]
        head = f"[{len(hits)} of {len(lines)} notes match; showing best {len(shown)}]"
    else:
        shown = _newest_within([_render_note(l) for l in lines[-RECALL_RECENT:]],
                               MAX_OUTPUT - 120)
        head = (f"[{len(lines)} notes total; showing newest {len(shown)}. "
                "Pass a query to search older ones]") if len(shown) < len(lines) else ""
    return (head + "\n" + "\n".join(shown)).strip()


def _list_dir(ctx, path):
    full = _safe_path(ctx, path)
    if not os.path.isdir(full):
        return f"Not a directory: {path}"
    shown, hidden = [], 0
    for name in sorted(os.listdir(full)):
        if name in IGNORE_DIRS:
            hidden += 1
            continue
        shown.append(name + ("/" if os.path.isdir(os.path.join(full, name)) else ""))
    if len(shown) > 200:
        extra = len(shown) - 200
        shown = shown[:200] + [f"... and {extra} more"]
    if hidden:
        shown.append(f"({hidden} noise entries hidden, e.g. .git, node_modules)")
    return "\n".join(shown) if shown else "(empty directory)"


def _read_file(ctx, path, start_line=None, end_line=None):
    full = _safe_path(ctx, path)
    if not os.path.isfile(full):
        return f"No such file: {path}"
    if os.path.splitext(full)[1].lower() in BINARY_EXT:
        return f"Binary file, not reading: {path}"
    if os.path.getsize(full) > MAX_READ_BYTES:
        return f"File too large to read whole ({os.path.getsize(full)} bytes). Use search_code to find the part you need."
    try:
        start = max(int(start_line or 1), 1)
        end = int(end_line) if end_line else None
    except (TypeError, ValueError):
        return "start_line and end_line must be integers."
    with open(full, encoding="utf-8", errors="ignore") as fh:
        lines = fh.read().splitlines()
    total = len(lines)
    if total == 0:
        return "(empty file)"
    if start > total:
        return f"File has only {total} lines."
    end = min(end if end else start + READ_MAX_LINES - 1, total)
    out, used, last = [], 0, start - 1
    for i in range(start, end + 1):
        line = f"{i}: {lines[i - 1]}"
        if len(line) > 400:
            line = line[:400] + " ..."
        if out and used + len(line) + 1 > READ_CHAR_BUDGET:
            break
        out.append(line)
        used += len(line) + 1
        last = i
    result = f"[{path} - lines {start}-{last} of {total}]\n" + "\n".join(out)
    if last < total:
        result += f"\n[more: continue with start_line={last + 1}]"
    return result


def _write_file(ctx, path, content):
    full = _safe_path(ctx, path)
    err = _write_guard(ctx, full)
    if err:
        return err
    if not isinstance(content, str):
        return "content must be a string."
    if os.path.isfile(full):
        desc = f"Overwrite existing file {full} ({os.path.getsize(full)} bytes -> {len(content)} chars)"
    else:
        desc = f"Create file {full} ({len(content)} chars)"
    if not ctx.ask_permission(desc):
        return "Denied by user."
    os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        fh.write(content)
    return f"Wrote {len(content)} chars to {path}"


def _edit_file(ctx, path, old_text, new_text):
    full = _safe_path(ctx, path)
    err = _write_guard(ctx, full)
    if err:
        return err
    if not os.path.isfile(full):
        return f"No such file: {path} (use write_file to create a new file)."
    if not isinstance(old_text, str) or not isinstance(new_text, str) or old_text == "":
        return "old_text must be a non-empty string and new_text must be a string."
    try:
        with open(full, encoding="utf-8", newline="") as fh:
            text = fh.read()
    except UnicodeDecodeError:
        return "File is not valid UTF-8; refusing to edit it."
    if "\r\n" in text:  # keep Windows line endings intact
        old_text = old_text.replace("\r\n", "\n").replace("\n", "\r\n")
        new_text = new_text.replace("\r\n", "\n").replace("\n", "\r\n")
    count = text.count(old_text)
    if count == 0:
        return "old_text not found. Use read_file again and copy the text exactly, including indentation."
    if count > 1:
        return f"old_text matches {count} places. Include more surrounding lines so it is unique."
    desc = f"Edit {full}\n    - {old_text[:150]!r}\n    + {new_text[:150]!r}"
    if not ctx.ask_permission(desc):
        return "Denied by user."
    with open(full, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old_text, new_text, 1))
    return f"Edited {path}: replaced 1 occurrence ({len(old_text)} -> {len(new_text)} chars)."


def _run_command(ctx, command):
    if not ctx.allow_commands:
        return "Shell commands are disabled for this session."
    low = " ".join(str(command).lower().split())
    if any(" ".join(b.lower().split()) in low for b in ctx.blocked):
        return "Blocked command (matches the blocklist in config.json)."
    if not ctx.ask_permission(f"Run command: {command}"):
        return "Denied by user."
    try:
        proc = subprocess.run(
            command, shell=True, cwd=ctx.workdir, capture_output=True,
            text=True, timeout=120, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return "Command timed out after 120s."
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    out = clip(out.strip() or "(no output)", MAX_OUTPUT)
    return f"exit code: {proc.returncode}\n{out}"


def _search_code(ctx, pattern, path="."):
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return f"Invalid regex: {e}"
    root = _safe_path(ctx, path or ".")
    if not os.path.isdir(root):
        return f"Not a directory: {path}"
    matches = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS and not d.startswith("."))
        for name in sorted(files):
            fp = os.path.join(cur, name)
            if os.path.splitext(fp)[1].lower() in BINARY_EXT:
                continue
            try:
                if os.path.getsize(fp) > 1_000_000:
                    continue
                with open(fp, encoding="utf-8", errors="ignore") as fh:
                    for i, line in enumerate(fh, 1):
                        if rx.search(line):
                            matches.append(f"{os.path.relpath(fp, root)}:{i}: {line.strip()[:200]}")
                            if len(matches) >= 100:
                                return "\n".join(matches) + "\n(stopped at 100 matches)"
            except OSError:
                continue
    return "\n".join(matches) if matches else "No matches."


def _html_to_text(raw):
    t = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", raw)
    t = re.sub(r"(?s)<!--.*?-->", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|pre|section|article)>", "\n", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = htmllib.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n\n", t)
    return t.strip()


def _fetch_url(ctx, url):
    import requests
    if not str(url).startswith(("http://", "https://")):
        return "URL must start with http:// or https://"
    try:
        with requests.get(url, timeout=20, stream=True,
                          headers={"User-Agent": "mini-coder/1.0"}) as r:
            raw = b""
            for chunk in r.iter_content(65536):
                raw += chunk
                if len(raw) > MAX_FETCH_BYTES:
                    break
            status = r.status_code
            ctype = r.headers.get("content-type", "")
            text = raw.decode(r.encoding or "utf-8", errors="ignore")
    except requests.RequestException as e:
        return f"Fetch failed: {e}"
    if "html" in ctype.lower() or text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        text = _html_to_text(text)
    if len(text) > MAX_OUTPUT - 100:
        text = text[:MAX_OUTPUT - 100] + "\n... (truncated)"
    return f"HTTP {status}\n{text}"


IMPLEMENTATIONS = {
    "remember": _remember,
    "recall": _recall,
    "list_dir": _list_dir,
    "read_file": _read_file,
    "edit_file": _edit_file,
    "write_file": _write_file,
    "run_command": _run_command,
    "search_code": _search_code,
    "fetch_url": _fetch_url,
}


def dispatch(name, args, ctx):
    fn = IMPLEMENTATIONS.get(name)
    if fn is None:
        return f"Unknown tool: {name}"
    if not isinstance(args, dict):
        args = {}
    try:
        return fn(ctx, **args)
    except TypeError as e:
        return f"Bad arguments for {name}: {e}"
    except Exception as e:
        return f"Tool error: {type(e).__name__}: {e}"
