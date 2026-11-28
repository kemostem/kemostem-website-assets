"""Local web UI server for mini-coder: serves static/index.html and a streaming chat API."""
import json
import os
import queue
import threading

from flask import Flask, Response, request, send_from_directory

from agent import Agent, AgentError

HERE = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__, static_folder=os.path.join(HERE, "static"))

SESSIONS = {}


def load_config():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as fh:
        return json.load(fh)


CONFIG = load_config()


def sse(obj):
    return "data: " + json.dumps(obj) + "\n\n"


@app.route("/")
def index():
    return send_from_directory(os.path.join(HERE, "static"), "index.html")


@app.route("/api/info")
def info():
    return {"model": CONFIG["model"]}


@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.get_json(force=True)
    sid = str(data.get("session_id") or "default")
    message = (data.get("message") or "").strip()
    allow_commands = bool(data.get("allow_commands"))
    if not message:
        return Response(sse({"type": "error", "text": "Empty message."}),
                        mimetype="text/event-stream")

    history = SESSIONS.setdefault(sid, [])
    history.append({"role": "user", "content": message})
    q = queue.Queue()

    def worker():
        try:
            agent = Agent(
                CONFIG,
                ask_permission=lambda _d: True,
                allow_commands=allow_commands,
                on_delta=lambda d: q.put(("delta", d)),
                on_tool=lambda n, a: q.put(("tool", (n, a))),
            )
            reply, new = agent.chat(history)
            history.extend(new)
            q.put(("done", reply))
        except AgentError as e:
            history.pop()
            q.put(("error", str(e)))

    threading.Thread(target=worker, daemon=True).start()

    def generate():
        while True:
            kind, payload = q.get()
            if kind == "delta":
                yield sse({"type": "delta", "text": payload})
            elif kind == "tool":
                name, args = payload
                yield sse({"type": "tool", "name": name, "args": args})
            elif kind == "done":
                yield sse({"type": "done", "text": payload})
                break
            else:
                yield sse({"type": "error", "text": payload})
                break

    return Response(generate(), mimetype="text/event-stream")


@app.route("/api/reset", methods=["POST"])
def reset():
    data = request.get_json(force=True)
    SESSIONS.pop(str(data.get("session_id") or "default"), None)
    return {"ok": True}


if __name__ == "__main__":
    port = CONFIG.get("web_port", 7860)
    print(f"mini-coder web UI  ->  http://localhost:{port}  (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=port, threaded=True)
