"""Core agent loop: talks to a local Ollama model and lets it call tools when needed."""
import json

import requests

import tools as toolmod

SYSTEM_PROMPT = """You are a helpful personal coding assistant running locally on the user's PC.
You have tools for exploring files, reading and editing code, searching, running shell
commands, and fetching web pages.

Rules:
- Use a tool whenever checking something would make your answer more accurate. Don't guess
  about the user's files: look at them.
- Prefer read-only tools (list_dir, read_file, search_code) unless a change is clearly wanted.
- After using tools, explain concisely what you found or changed.
- If a task is simple, just answer directly without tools.
"""


class AgentError(Exception):
    pass


class Agent:
    def __init__(self, config, ask_permission=None, on_delta=None, on_tool=None,
                 allow_commands=True):
        self.config = config
        self.ask_permission = ask_permission or (lambda _desc: True)
        self.on_delta = on_delta
        self.on_tool = on_tool
        self.allow_commands = allow_commands
        self.max_rounds = config.get("max_tool_rounds", 8)

    def _url(self, path):
        return self.config["ollama_url"].rstrip("/") + path

    def chat(self, history):
        """Run the agent until it produces a final answer.

        history: list of {"role": ..., "content": ...} messages, ending with the
        user's new message. Returns (final_text, new_messages) where new_messages
        excludes the user's message and should be appended to history.
        """
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history
        base_len = len(messages)
        for _ in range(self.max_rounds):
            reply = self._call_model(messages)
            messages.append(reply)
            calls = reply.get("tool_calls") or []
            if not calls:
                return reply.get("content", ""), messages[base_len:]
            for call in calls:
                result = self._execute(call)
                messages.append({"role": "tool", "content": result})
        return ("I hit my tool-use limit for this turn. Ask me to continue if you want more.",
                messages[base_len:])

    def _call_model(self, messages):
        payload = {
            "model": self.config["model"],
            "messages": messages,
            "tools": toolmod.schemas(),
            "stream": True,
        }
        content_parts = []
        tool_calls = []
        try:
            with requests.post(self._url("/api/chat"), json=payload,
                               stream=True, timeout=600) as r:
                if r.status_code == 404:
                    raise AgentError(
                        f"Model '{self.config['model']}' not found. Run: "
                        f"ollama pull {self.config['model']}"
                    )
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        raise AgentError(chunk["error"])
                    msg = chunk.get("message") or {}
                    delta = msg.get("content")
                    if delta:
                        content_parts.append(delta)
                        if self.on_delta:
                            self.on_delta(delta)
                    if msg.get("tool_calls"):
                        tool_calls.extend(msg["tool_calls"])
        except requests.ConnectionError:
            raise AgentError(
                f"Could not reach Ollama at {self.config['ollama_url']}. "
                "Is it running? Try: ollama serve"
            )
        reply = {"role": "assistant", "content": "".join(content_parts)}
        if tool_calls:
            reply["tool_calls"] = tool_calls
        return reply

    def _execute(self, call):
        fn = call.get("function") or {}
        name = fn.get("name", "")
        raw = fn.get("arguments")
        if isinstance(raw, str):
            try:
                args = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                args = {}
        elif isinstance(raw, dict):
            args = raw
        else:
            args = {}

        if self.on_tool:
            summary = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in list(args.items())[:3])
            self.on_tool(name, summary)

        ctx = toolmod.ToolContext(
            workdir=self.config.get("workdir", "."),
            ask_permission=self.ask_permission,
            allow_commands=self.allow_commands,
            blocked=self.config.get("blocked_commands", []),
        )
        result = toolmod.dispatch(name, args, ctx)
        if len(result) > toolmod.MAX_OUTPUT:
            result = result[:toolmod.MAX_OUTPUT] + "\n... (truncated)"
        return json.dumps({"tool": name, "result": result})
