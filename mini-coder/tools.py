"""Tool registry: the "hands" of the agent. The model calls these when it decides it needs to."""
import json
import os
import re
import subprocess

IGNORE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__",
    ".idea", ".vscode", "dist", "build", ".ollama", "site-packages",
}
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".tar", ".gz",
              ".exe", ".dll", ".so", ".dylib", ".bin", ".woff", ".mp3", ".mp4"}
DEFAULT_BLOCKED = ["rm -rf /", "mkfs", "dd if=", ":(){", "shutdown", "reboot"]
MAX_OUTPUT = 6000


class ToolContext:
    def __init__(self, workdir=".", ask_permission=None, allow_commands=True, blocked=None):
        self.workdir = os.path.abspath(workdir)
        self.ask_permission = ask_permission or (lambda _desc: True)
        self.allow_commands = allow_commands
        self.blocked = list(blocked or []) + DEFAULT_BLOCKED


SCHEMAS = [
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
            "description": "Read a text file, optionally a line range. Use before editing a file.",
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
            "name": "write_file",
            "description": "Create or overwrite a text file with the given content. Asks the user for permission first.",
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


def _safe_path(ctx, path):
    full = os.path.abspath(os.path.join(ctx.workdir, path))
    return full


def _list_dir(ctx, path):
    full = _safe_path(ctx, path)
    if not os.path.isdir(full):
        return f"Not a directory: {path}"
    entries = []
    for name in sorted(os.listdir(full)):
        p = os.path.join(full, name)
        entries.append(name + ("/" if os.path.isdir(p) else ""))
    if not entries:
        return "(empty directory)"
    return "\n".join(entries)


def _read_file(ctx, path, start_line=None, end_line=None):
    full = _safe_path(ctx, path)
    if not os.path.isfile(full):
        return f"No such file: {path}"
    if os.path.splitext(full)[1].lower() in BINARY_EXT:
        return f"Binary file, not reading: {path}"
    with open(full, encoding="utf-8", errors="ignore") as fh:
        lines = fh.readlines()
    start = max(int(start_line or 1), 1)
    end = int(end_line) if end_line else min(len(lines), start + 399)
    chunk = lines[start - 1:end]
    numbered = "".join(f"{start + i}: {l}" for i, l in enumerate(chunk))
    return numbered or "(empty file)"


def _write_file(ctx, path, content):
    full = _safe_path(ctx, path)
    if not ctx.ask_permission(f"Write file {full} ({len(content)} chars)"):
        return "Denied by user."
    os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        fh.write(content)
    return f"Wrote {len(content)} chars to {path}"


def _run_command(ctx, command):
    if not ctx.allow_commands:
        return "Shell commands are disabled for this session."
    low = command.lower()
    if any(b.lower() in low for b in ctx.blocked):
        return "Blocked command (matches the blocklist in config.json)."
    if not ctx.ask_permission(f"Run command: {command}"):
        return "Denied by user."
    try:
        proc = subprocess.run(
            command, shell=True, cwd=ctx.workdir, capture_output=True,
            text=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        return "Command timed out after 120s."
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    out = out.strip() or "(no output)"
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + "\n... (truncated)"
    return f"exit code: {proc.returncode}\n{out}"


def _search_code(ctx, pattern, path="."):
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return f"Invalid regex: {e}"
    root = _safe_path(ctx, path)
    if not os.path.isdir(root):
        return f"Not a directory: {path}"
    matches = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS and not d.startswith(".")]
        for name in files:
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


def _fetch_url(ctx, url):
    import requests
    if not url.startswith(("http://", "https://")):
        return "URL must start with http:// or https://"
    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": "mini-coder/1.0"})
    except requests.RequestException as e:
        return f"Fetch failed: {e}"
    text = r.text[:MAX_OUTPUT]
    return f"HTTP {r.status_code}\n{text}"


IMPLEMENTATIONS = {
    "list_dir": _list_dir,
    "read_file": _read_file,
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
