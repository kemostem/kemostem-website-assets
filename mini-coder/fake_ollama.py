"""A scripted stand-in for Ollama's /api/chat so the agent can be tested without a real model."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def text_reply(*parts):
    return {"kind": "chunks",
            "chunks": [{"message": {"role": "assistant", "content": p}} for p in parts]}


def tool_reply(name, args, content=""):
    msg = {"role": "assistant", "content": content,
           "tool_calls": [{"function": {"name": name, "arguments": args}}]}
    return {"kind": "chunks", "chunks": [{"message": msg}]}


def raw_chunks(*chunks):
    return {"kind": "chunks", "chunks": list(chunks)}


def error_reply(status, body):
    return {"kind": "status", "status": status, "body": body}


class FakeOllama:
    def __init__(self):
        self.script = []
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                outer.requests.append(payload)
                item = outer.script.pop(0) if outer.script else text_reply("(script exhausted)")
                if item["kind"] == "status":
                    data = json.dumps(item["body"]).encode()
                    self.send_response(item["status"])
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if payload.get("stream") is False:
                    text = "".join(c.get("message", {}).get("content", "") for c in item["chunks"])
                    data = json.dumps({"message": {"role": "assistant", "content": text}, "done": True,
                                       "eval_count": 50, "eval_duration": 2_000_000_000,
                                       "prompt_eval_count": 400, "prompt_eval_duration": 1_000_000_000}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for chunk in item["chunks"]:
                    chunk = dict(chunk)
                    chunk.setdefault("done", False)
                    self.wfile.write((json.dumps(chunk) + "\n").encode())
                    self.wfile.flush()
                final = {"message": {"role": "assistant", "content": ""}, "done": True,
                         "eval_count": 50, "eval_duration": 2_000_000_000,
                         "prompt_eval_count": 400, "prompt_eval_duration": 1_000_000_000}
                self.wfile.write((json.dumps(final) + "\n").encode())

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.01), daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
