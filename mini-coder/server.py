"""Local web UI server for mini-coder: serves static/index.html and a streaming chat API."""
import os
import queue
import re
import threading
from datetime import datetime

from flask import Flask, Response, request, send_from_directory
import json

from agent import Agent, AgentError, load_config

HERE = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__, static_folder=os.path.join(HERE, "static"))

SESSIONS = {}
LOCKS = {}
LOCKS_GUARD = threading.Lock()
SAVE_LOCK = threading.Lock()

CONFIG = load_config()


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
    with SAVE_LOCK:
        try:
            with open(_sessions_path(), "w", encoding="utf-8") as fh:
                json.dump(SESSIONS, fh)
        except OSError:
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


def _save_attachments(workdir, attachments):
    """Save files attached from the web UI into <workdir>/uploads/ and return their paths."""
    root = os.path.join(os.path.abspath(workdir), "uploads")
    os.makedirs(root, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = []
    for att in (attachments or [])[:MAX_ATTACHMENTS]:
        if not isinstance(att, dict):
            continue
        name = os.path.basename(str(att.get("name") or "file.txt"))
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name) or "file.txt"
        content = att.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        if len(content) > MAX_ATTACHMENT_CHARS:
            content = content[:MAX_ATTACHMENT_CHARS] + "\n... (truncated)"
        fname = f"{stamp}_{name}"
        with open(os.path.join(root, fname), "w", encoding="utf-8") as fh:
            fh.write(content)
        saved.append(f"uploads/{fname}")
    return saved


@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.get_json(force=True)
    sid = str(data.get("session_id") or "default")
    message = (data.get("message") or "").strip()
    allow_commands = bool(data.get("allow_commands"))
    allow_writes = bool(data.get("allow_writes"))
    saved = _save_attachments(CONFIG.get("workdir", "."), data.get("attachments"))
    if saved:
        note = ("[The user attached files, saved to: " + ", ".join(saved)
                + ". Use read_file to view them before answering.]")
        message = (message + "\n\n" + note) if message else note
    if not message:
        return sse_response(sse({"type": "error", "text": "Empty message."}))

    lock = _lock_for(sid)
    if not lock.acquire(blocking=False):
        return sse_response(sse({"type": "error", "text": "Still working on your previous message."}))

    history = SESSIONS.setdefault(sid, [])
    history.append({"role": "user", "content": message})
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
            )
            reply, new = agent.chat(history)
            history.extend(new)
            save_sessions()
            result = ("done", reply)
        except AgentError as e:
            history.pop()
            result = ("error", str(e))
        except Exception as e:  # never leave the browser waiting forever
            history.pop()
            result = ("error", f"Unexpected error: {type(e).__name__}: {e}")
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
