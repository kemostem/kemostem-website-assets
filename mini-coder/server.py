"""Local web UI server for mini-coder: serves static/index.html and a streaming chat API."""
import os
import queue
import re
import threading
from datetime import datetime

from flask import Flask, Response, request, send_from_directory
import json

from agent import Agent, AgentError, ensure_workspace, load_config

HERE = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__, static_folder=os.path.join(HERE, "static"))
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 5 attachments of up to ~500 KB, with JSON overhead

SESSIONS = {}
LOCKS = {}
LOCKS_GUARD = threading.Lock()
SAVE_LOCK = threading.Lock()

CONFIG = load_config()
if CONFIG.get("workdir") and not os.path.isabs(CONFIG["workdir"]):
    CONFIG["workdir"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), CONFIG["workdir"])
ensure_workspace(CONFIG)


def _sessions_path():
    folder = os.path.join(os.path.abspath(CONFIG.get("workdir", ".")), ".mini-coder")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "sessions.json")


def load_sessions():
    try:
        with open(_sessions_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            SESSIONS.update({str(k): v for k, v in data.items() if isinstance(v, list)})
    except (OSError, ValueError):
        pass


def save_sessions():
    """Write all sessions atomically (temp file + rename) so a crash never leaves a half-written file."""
    with SAVE_LOCK:
        try:
            snapshot = {k: list(v) for k, v in list(SESSIONS.items())}
            path = _sessions_path()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snapshot, fh)
            os.replace(tmp, path)
        except (OSError, TypeError, ValueError, RuntimeError):
            pass


def _lock_for(sid):
    with LOCKS_GUARD:
        return LOCKS.setdefault(sid, threading.Lock())


def sse(obj):
    return "data: " + json.dumps(obj) + "\n\n"


def sse_response(body):
    return Response(body, mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/")
def index():
    return send_from_directory(os.path.join(HERE, "static"), "index.html")


@app.route("/api/info")
def info():
    return {"model": CONFIG["model"]}


MAX_ATTACHMENTS = 5
MAX_ATTACHMENT_CHARS = 200_000
INLINE_FILE_CHARS = 4000     # a file this small is pasted into the message: no tool round needed
INLINE_TOTAL_CHARS = 8000    # cap on all inlined files together


def _save_attachments(workdir, attachments):
    """Save attached files into <workdir>/uploads/. Returns a note for the model, or "" if none."""
    items = []
    for att in (attachments or [])[:MAX_ATTACHMENTS]:
        if not isinstance(att, dict):
            continue
        content = att.get("content")
        if isinstance(content, str) and content.strip():
            items.append((str(att.get("name") or "file.txt"), content))
    if not items:
        return ""
    root = os.path.join(os.path.abspath(workdir), "uploads")
    os.makedirs(root, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    parts, inline_used = [], 0
    for name, content in items:
        name = os.path.basename(name.replace("\\", "/"))
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name) or "file.txt"
        truncated = len(content) > MAX_ATTACHMENT_CHARS
        if truncated:
            content = content[:MAX_ATTACHMENT_CHARS] + "\n... (truncated)"
        fname, n = f"{stamp}_{name}", 1
        while os.path.exists(os.path.join(root, fname)):   # same name twice in one second
            n += 1
            fname = f"{stamp}_{n}_{name}"
        with open(os.path.join(root, fname), "w", encoding="utf-8") as fh:
            fh.write(content)
        rel = f"uploads/{fname}"
        lines = content.count("\n") + 1
        if len(content) <= INLINE_FILE_CHARS and inline_used + len(content) <= INLINE_TOTAL_CHARS:
            inline_used += len(content)
            parts.append(f"--- {name} (saved as {rel}) ---\n{content}\n--- end of {name} ---")
        else:
            extra = " The upload was cut at %d characters." % MAX_ATTACHMENT_CHARS if truncated else ""
            parts.append(f"{rel}: {lines} lines, {len(content)} chars.{extra} Too big to show whole: "
                         "use search_code to find the part you need, then read_file with "
                         "start_line/end_line.")
    return "[The user attached files.]\n" + "\n".join(parts)


@app.errorhandler(413)
def too_large(_e):
    return sse_response(sse({"type": "error", "text": "That upload is too large (limit 8 MB per message)."}))


@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.get_json(force=True, silent=True) or {}
    sid = str(data.get("session_id") or "default")
    message = (data.get("message") or "").strip()
    allow_commands = bool(data.get("allow_commands"))
    allow_writes = bool(data.get("allow_writes"))
    if not message and not data.get("attachments"):
        return sse_response(sse({"type": "error", "text": "Empty message."}))

    lock = _lock_for(sid)
    if not lock.acquire(blocking=False):
        return sse_response(sse({"type": "error", "text": "Still working on your previous message."}))
    try:
        note = _save_attachments(CONFIG.get("workdir", "."), data.get("attachments"))
        if note:
            message = (message + "\n\n" + note) if message else note
        if not message:
            lock.release()
            return sse_response(sse({"type": "error", "text": "Empty message."}))
        history = SESSIONS.setdefault(sid, [])
        history.append({"role": "user", "content": message})
    except Exception:
        lock.release()
        raise
    q = queue.Queue()

    def worker():
        result = ("error", "Unexpected error.")
        try:
            agent = Agent(
                CONFIG,
                ask_permission=lambda _d: True,  # the UI checkboxes are the consent
                allow_commands=allow_commands,
                allow_writes=allow_writes,
                on_delta=lambda d: q.put(("delta", d)),
                on_tool=lambda n, a: q.put(("tool", (n, a))),
                on_stats=lambda s: q.put(("stats", s)),
                on_status=lambda t: q.put(("status", t)),
            )
            reply, new = agent.chat(history)
            history.extend(new)
            result = ("done", reply)
        except AgentError as e:
            history.pop()
            result = ("error", str(e))
        except Exception as e:  # never leave the browser waiting forever
            history.pop()
            result = ("error", f"Unexpected error: {type(e).__name__}: {e}")
        try:
            if result[0] == "done":
                save_sessions()   # separate from the try above: a save problem must never undo the reply
        finally:
            lock.release()
        q.put(result)

    threading.Thread(target=worker, daemon=True).start()

    def generate():
        while True:
            try:
                kind, payload = q.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"  # keep the connection alive while a big model loads
                continue
            if kind == "delta":
                yield sse({"type": "delta", "text": payload})
            elif kind == "tool":
                name, args = payload
                yield sse({"type": "tool", "name": name, "args": args})
            elif kind == "stats":
                yield sse({"type": "stats", **payload})
            elif kind == "status":
                yield sse({"type": "status", "text": payload})
            elif kind == "done":
                yield sse({"type": "done", "text": payload})
                break
            else:
                yield sse({"type": "error", "text": payload})
                break

    return sse_response(generate())


@app.route("/api/reset", methods=["POST"])
def reset():
    data = request.get_json(force=True)
    SESSIONS.pop(str(data.get("session_id") or "default"), None)
    save_sessions()
    return {"ok": True}


if __name__ == "__main__":
    load_sessions()
    port = CONFIG.get("web_port", 7860)
    print(f"mini-coder web UI  ->  http://localhost:{port}  (Ctrl+C to stop)")
    print(f"conversations are remembered in {_sessions_path()}")
    app.run(host="127.0.0.1", port=port, threaded=True)
