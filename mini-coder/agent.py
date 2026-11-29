"""Core agent loop: talks to a local Ollama model and lets it call tools when needed."""
import json
import os
import re

import requests

import tools as toolmod

DEFAULTS = {
    "model": "qwen3-coder:30b",   # MoE: ~19 GB RAM, ~3B active per token; set qwen2.5-coder:3b for low-RAM machines
    "ollama_url": "http://localhost:11434",
    "max_tool_rounds": 8,
    "workdir": "workspace",       # dedicated folder for the user's files; keeps the agent out of its own code
    "web_port": 7860,
    "num_ctx": 16384,             # context window; Ollama's own default is small and silently truncates
    "temperature": 0.2,           # low = more reliable tool calls
    "keep_alive": "30m",          # keep the model loaded between messages (default unloads after 5 min)
    "max_response_tokens": 4096,  # stops runaway generations
    "restrict_writes_to_workdir": True,
    "rules_file": "RULES.md",     # coding rules injected into the system prompt; set to "" to disable
    "note_examples_file": "NOTE_EXAMPLES.md",  # good/bad memory-note examples; set to "" to disable
    "memory_prompt_chars": 1500,  # newest long-term notes placed in the system prompt (0 = off)
    "blocked_commands": [],
}

CHARS_PER_TOKEN = 3.0     # conservative for code
RESERVE_TOKENS = 1200     # room kept free for the model's reply
SHRUNK_TOOL_CHARS = 300

EMPTY_REPLY = "(The model returned an empty reply. Try rephrasing, or use /reset.)"
LIMIT_REPLY = "I hit my tool-use limit for this turn. Ask me to continue if you want more."
DUPLICATE_NOTE = ("You already ran this exact call and its result is above. "
                  "Use that result instead of repeating the call.")
SUMMARY_TAG = "[Summary of earlier conversation]"
KEEP_FRACTION = 0.55            # compact down to about this share of the budget (avoids re-compacting every turn)
HARD_CAP_FACTOR = 3             # if summarizing keeps failing, stored history is trimmed beyond this many budgets
SUMMARY_ALLOWANCE_CHARS = 2000  # headroom left when compacting, for the summary itself
SUMMARY_KEEP_CHARS = 2500       # an earlier summary is passed on almost whole when re-summarized
SUMMARY_SYSTEM = ("You compress old conversation history. Write a dense summary of the "
                  "facts, decisions, file paths, and unfinished work it contains. Maximum "
                  "200 words. Plain text, no preamble.")
SUMMARY_FALLBACK = "[Older messages were dropped to save space; details are lost.]"


def load_config(path=None):
    path = (path or os.environ.get("MINI_CODER_CONFIG")
            or os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"))
    with open(path, encoding="utf-8") as fh:
        return {**DEFAULTS, **json.load(fh)}


RULES_MAX_CHARS = 9000
NOTE_EXAMPLES_MAX_CHARS = 3400


def load_rules(config):
    """Load the coding-rules file (next to agent.py) for the system prompt."""
    fname = config.get("rules_file")
    if not fname:
        return ""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError:
        return ""
    if len(text) > RULES_MAX_CHARS:
        suffix = "\n... (rules truncated)"
        text = text[:RULES_MAX_CHARS - len(suffix)] + suffix
    return text


def load_note_examples(config):
    """Load the note-writing examples file (next to agent.py) for the system prompt."""
    fname = config.get("note_examples_file")
    if not fname:
        return ""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError:
        return ""
    if len(text) > NOTE_EXAMPLES_MAX_CHARS:
        text = text[:NOTE_EXAMPLES_MAX_CHARS] + "\n... (examples truncated)"
    return text


def build_system_prompt(workdir, rules="", notes="", examples=""):
    prompt = f"""You are a coding assistant running locally on the user's computer.
Working directory: {workdir} (relative paths resolve here).

Rules:
- Look before you answer: use list_dir, search_code and read_file instead of guessing about files.
- To change a file: read_file it first, then use edit_file with old_text copied exactly from the file. Use write_file only for new files or full rewrites.
- Use a tool only when it helps. Simple questions get a direct answer.
- The assistant's own program files (agent.py, tools.py, server.py, cli.py,
  config.json, RULES.md, NOTE_EXAMPLES.md, tests/, static/, install.sh, README.md)
  are not part of the user's project; never read or cite them as project files.
- Never repeat a tool call that already returned a result; use that result.
- If a tool returns an error, fix your arguments and try once more.
- Working method: read big files in chunks; after each chunk, remember one dense
  note (topic=<file path>, lines=<start>-<end>) before reading on. Use the result
  you already have instead of re-reading; never guess line numbers beyond a file's
  real length.
- When finished, reply briefly with what you found or changed. No filler.

Memory:
- You have long-term memory in the working folder: remember saves durable facts
  (user preferences, decisions, gotchas); recall searches them, best match first.
- Before reading a file for a task, call recall with topic=<file path>: it returns
  every saved section note for that file in line order, each with the exact
  read_file range. Read just those ranges instead of the whole file.
- When reading a long file in chunks (read_file start_line/end_line), call remember
  after each chunk with topic=<file path> and lines=<start>-<end>: one dense line
  about that section (key functions, ids, behaviours). Never one vague note for a
  whole file.
- When the user states a preference or makes a decision worth keeping, use remember.
- A conversation may begin with a message starting with "[Summary of earlier
  conversation]" — treat it as reliable context, not as a request.
"""
    if notes:
        prompt += ("\nLong-term notes saved so far (newest last; use recall to search older ones):\n"
                   + notes + "\n")
    if examples:
        prompt += ("\nNOTE-WRITING EXAMPLES (teaching material; the file names and facts "
                   "in them are invented, not from the user's project):\n" + examples + "\n")
    if rules:
        prompt += "\n" + rules + "\n"
    return prompt


def ensure_workspace(config, program_dir=None):
    """Prepare the working folder and move legacy data into it once.

    The agent used to work inside its own program folder by default, so it kept
    finding its own code (agent.py, tools.py, ...) and treating it as the user's
    project. The default workdir is now the dedicated workspace/ folder next to the
    code; existing memory/, uploads/ and .mini-coder/ from the old layout are moved
    there on first start. Only the standard layout is migrated - a workdir pointing
    at some other project is left untouched.
    """
    workdir = os.path.abspath(config.get("workdir", "."))
    program_dir = os.path.abspath(program_dir or os.path.dirname(os.path.abspath(__file__)))
    if workdir == program_dir:
        return
    os.makedirs(workdir, exist_ok=True)
    if workdir != os.path.join(program_dir, "workspace"):
        return
    for name in ("memory", "uploads", ".mini-coder"):
        src = os.path.join(program_dir, name)
        dst = os.path.join(workdir, name)
        if os.path.isdir(src) and not os.path.exists(dst):
            try:
                os.replace(src, dst)
            except OSError:
                pass


class AgentError(Exception):
    pass


# ---------------------------------------------------------------- helpers

def _parse_args(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _normalize_calls(calls):
    out = []
    for c in calls:
        fn = (c or {}).get("function") or {}
        out.append({"function": {"name": fn.get("name", ""),
                                 "arguments": _parse_args(fn.get("arguments"))}})
    return out


_TOOL_TAG = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.S)


def parse_text_tool_calls(text, names):
    """Small models sometimes print a tool call as text instead of using the tool API.

    Understands <tool_call>{...}</tool_call> blocks and a bare JSON object/list (optionally in a
    ```json fence). Returns (calls, remaining_text); calls is [] when the text is not a tool call.
    """
    t = text.strip()
    if not t:
        return [], text
    tagged = _TOOL_TAG.findall(t)
    if tagged:
        candidates = tagged
        remainder = _TOOL_TAG.sub("", t).strip()
    else:
        fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S)
        body = fence.group(1) if fence else t
        if body[:1] not in ("{", "["):
            return [], text
        candidates = [body]
        remainder = ""
    calls = []
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            return [], text
        for item in (obj if isinstance(obj, list) else [obj]):
            if not isinstance(item, dict):
                return [], text
            inner = item.get("function") if isinstance(item.get("function"), dict) else {}
            name = item.get("name") or inner.get("name")
            args = item.get("arguments", item.get("parameters", inner.get("arguments", {})))
            if name not in names:
                return [], text
            calls.append({"function": {"name": name, "arguments": args}})
    return calls, remainder


def _classify(s):
    """Decide how to stream: 'emit' now, 'hold' (looks like a text tool call), or 'wait' for more."""
    s = s.lstrip()
    if not s:
        return "wait"
    if s[0] in "{[":
        return "hold"
    for marker in ("<tool_call>", "```json"):
        if s.startswith(marker):
            return "hold"
        if marker.startswith(s):
            return "wait"
    return "emit"


def _size(m):
    n = len(m.get("content") or "")
    if m.get("tool_calls"):
        n += len(json.dumps(m["tool_calls"]))
    return n + 20


# ------------------------------------------------------------------ agent

class Agent:
    def __init__(self, config, ask_permission=None, on_delta=None, on_tool=None,
                 on_stats=None, allow_commands=True, allow_writes=True, on_status=None):
        self.config = {**DEFAULTS, **config}
        self.ask_permission = ask_permission or (lambda _desc: True)
        self.on_delta = on_delta
        self.on_tool = on_tool
        self.on_stats = on_stats
        self.on_status = on_status
        self._chunk_reads = {}    # per-turn read tracking (reset in chat())
        self._eof_warned = set()
        self.allow_commands = allow_commands
        self.allow_writes = allow_writes
        self.max_rounds = self.config["max_tool_rounds"]
        self.num_ctx = int(self.config["num_ctx"])
        notes = toolmod.recent_notes(self.config["workdir"], int(self.config["memory_prompt_chars"] or 0))
        self.system_prompt = build_system_prompt(
            os.path.abspath(self.config["workdir"]), load_rules(self.config), notes,
            load_note_examples(self.config))
        schema_chars = len(json.dumps(toolmod.schemas()))
        self.budget_chars = (int(self.num_ctx * CHARS_PER_TOKEN)
                             - int(RESERVE_TOKENS * CHARS_PER_TOKEN) - schema_chars)

    def _url(self, path):
        return self.config["ollama_url"].rstrip("/") + path

    def _emit(self, text):
        if text and self.on_delta:
            self.on_delta(text)

    # ---- conversation loop

    def chat(self, history):
        """Run the agent until it produces a final answer.

        history: list of {"role": ..., "content": ...} messages, ending with the
        user's new message. Returns (final_text, new_messages) where new_messages
        excludes the user's message and should be appended to history.

        May compact history in place: old turns beyond the context budget are
        replaced by a model-written summary instead of being silently dropped.
        """
        self._compact_history(history)
        messages = [{"role": "system", "content": self.system_prompt}] + history
        base_len = len(messages)
        seen = set()
        self._chunk_reads = {}   # per-turn: path -> line ranges already read
        self._eof_warned = set() # per-turn: files the model already read past the end of
        for _ in range(self.max_rounds):
            reply = self._call_model(messages)
            calls = reply.get("tool_calls") or []
            if not calls and not reply["content"].strip():
                reply["content"] = EMPTY_REPLY
                self._emit(EMPTY_REPLY)
            messages.append(reply)
            if not calls:
                return reply["content"], messages[base_len:]
            for call in calls:
                name, result = self._execute(call, seen)
                messages.append({"role": "tool", "tool_name": name, "content": result})
        return self._wrap_up(messages, base_len)

    # ---- make the model check its work instead of grinding on

    _READ_HEADER = re.compile(r"^\[(.+) - lines (\d+)-(\d+) of (\d+)\]")
    READ_OVERLAP_FRACTION = 0.25  # a re-read overlapping a prior read this much is a loop

    def _read_guard(self, args, result):
        """Enforce chunk discipline on big-file reads: reject re-reads of covered
        ranges, demand a remember note after each chunk, and stop repeated reads
        past the end of the file."""
        m = self._READ_HEADER.match(result)
        if not m:
            if result.startswith("File has only"):
                path = str(args.get("path") or "?")
                if path in self._eof_warned:
                    return (result + " Stop guessing ranges for this file: every "
                            "start_line must be within its real length.")
                self._eof_warned.add(path)
            return result
        path, a, b, total = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
        covered = self._chunk_reads.setdefault(path, [])
        for pa, pb in covered:
            overlap = min(b, pb) - max(a, pa) + 1
            if overlap > 0 and overlap >= (b - a + 1) * self.READ_OVERLAP_FRACTION:
                return ("You already read lines %d-%d of %s, which covers this range. "
                        "Use that content or read a different range. Ranges already "
                        "read this turn: %s." % (pa, pb, path,
                                                 ", ".join(f"{x}-{y}" for x, y in covered)))
        covered.append((a, b))
        if total > 250:   # multi-chunk file: force note-taking between chunks
            result += (f"\n[Required next step: call remember now with topic={path}, "
                       f"lines={a}-{b} and one dense line about this section before "
                       "reading anything else.]")
        return result

    def _wrap_up(self, messages, base_len):
        """Tool limit reached: one final no-tools call so the turn ends with a real
        summary of what was learned and what is left, not a dead end."""
        self._status("Tool limit reached - summarizing progress...")
        wrapped = messages + [{"role": "user", "content":
            "Tool-use limit reached for this turn. Do not call any tools. Reply now "
            "with a short summary of what you have learned or changed so far and "
            "what is still unknown or left to do."}]
        try:
            reply = self._call_model(wrapped, allow_tools=False)
        except AgentError:
            reply = {"content": LIMIT_REPLY}
        text = (reply.get("content") or "").strip() or LIMIT_REPLY
        self._emit(text)
        messages.append({"role": "assistant", "content": text})
        return text, messages[base_len:]

    # ---- memory beyond the context window

    def _summarize(self, dropped):
        """Ask the model to compress dropped turns; returns "" on any failure."""
        convo = []
        for m in dropped:
            role = m.get("role", "?")
            content = m.get("content") or ""
            if m.get("tool_calls"):
                names = [((c or {}).get("function") or {}).get("name", "?") for c in m["tool_calls"]]
                content = content or "(called tools: " + ", ".join(names) + ")"
            if role == "tool":
                content = content[:300]
            if str(content).strip():
                keep = SUMMARY_KEEP_CHARS if str(content).startswith(SUMMARY_TAG) else 600
                convo.append(f"{role}: {str(content)[:keep]}")
        text = "\n".join(convo)[:20000]
        if not text.strip():
            return ""
        payload = {
            "model": self.config["model"],
            "messages": [{"role": "system", "content": SUMMARY_SYSTEM},
                         {"role": "user", "content": text}],
            "stream": False,
            "keep_alive": self.config["keep_alive"],
            "options": {"num_predict": 350, "temperature": 0.1,
                        "num_ctx": self.num_ctx},
        }
        try:
            r = requests.post(self._url("/api/chat"), json=payload, timeout=(10, 180))
            r.raise_for_status()
            return ((r.json().get("message") or {}).get("content") or "").strip()
        except (requests.RequestException, ValueError):
            return ""

    def _status(self, text):
        if self.on_status:
            self.on_status(text)

    def _compact_history(self, history):
        """Keep the stored conversation inside the context budget.

        1. Shorten old tool outputs (they are most of the bulk) - cheap, no model call.
        2. Still too big: replace the oldest whole turns with a model-written summary, keeping as
           many recent turns as fit in KEEP_FRACTION of the budget so we do not re-compact next turn.
        If the summary call fails nothing is thrown away (the per-call _fit still protects the
        prompt); stored history is only trimmed once it is far beyond the budget.
        """
        if not history:
            return
        sys_size = _size({"content": self.system_prompt})
        sizes = [_size(m) for m in history]
        if sum(sizes) + sys_size <= self.budget_chars:
            return
        user_idx = [i for i, m in enumerate(history) if m.get("role") == "user"]
        last_user = user_idx[-1] if user_idx else len(history)

        # step 1: shorten tool outputs from earlier turns, in place
        for i in range(last_user):
            m = history[i]
            if m.get("role") == "tool" and len(m.get("content") or "") > SHRUNK_TOOL_CHARS:
                m["content"] = m["content"][:SHRUNK_TOOL_CHARS] + "\n... (old output shortened)"
                sizes[i] = _size(m)
        if sum(sizes) + sys_size <= self.budget_chars:
            return

        # step 2: summarize the oldest turns, keeping recent whole turns
        target = int(self.budget_chars * KEEP_FRACTION) - SUMMARY_ALLOWANCE_CHARS
        keep_from = last_user
        running = sum(sizes[keep_from:])
        while keep_from > 0 and running + sizes[keep_from - 1] + sys_size <= target:
            keep_from -= 1
            running += sizes[keep_from]
        while keep_from < last_user and history[keep_from].get("role") != "user":
            keep_from += 1  # never start the kept history in the middle of a tool exchange
        dropped = history[:keep_from]
        if not dropped:
            return  # the current turn alone is over budget; _fit will shave it
        self._status("Compacting older conversation...")
        summary = self._summarize(dropped)
        if summary:
            history[:] = [{"role": "user", "content": f"{SUMMARY_TAG}\n{summary}"}] + history[keep_from:]
        elif sum(sizes) + sys_size > self.budget_chars * HARD_CAP_FACTOR:
            history[:] = [{"role": "user", "content": f"{SUMMARY_TAG}\n{SUMMARY_FALLBACK}"}] + history[keep_from:]

    # ---- keep the prompt inside the context window (also keeps CPU prompt processing fast)

    def _fit(self, messages):
        msgs = [dict(m) for m in messages]
        total = sum(_size(m) for m in msgs)
        if total <= self.budget_chars:
            return msgs
        # 1) shorten old tool outputs, oldest first
        for m in msgs:
            if total <= self.budget_chars:
                break
            if m.get("role") == "tool" and len(m.get("content") or "") > SHRUNK_TOOL_CHARS:
                before = _size(m)
                m["content"] = m["content"][:SHRUNK_TOOL_CHARS] + "\n... (old output shortened)"
                total -= before - _size(m)
        # 2) drop the oldest turns, never the system prompt or the latest user message
        users = [i for i, m in enumerate(msgs) if m.get("role") == "user"]
        last_user = users[-1] if users else 0
        start = 1
        while (total > self.budget_chars or msgs[start].get("role") != "user") and start < last_user:
            total -= _size(msgs[start])
            start += 1
        return [msgs[0]] + msgs[start:]

    # ---- talking to Ollama

    def _check_status(self, r):
        if r.status_code == 404:
            raise AgentError(
                f"Model '{self.config['model']}' not found. Run: ollama pull {self.config['model']}"
            )
        if r.status_code >= 400:
            try:
                parsed = r.json()
            except ValueError:
                parsed = None
            err = (parsed.get("error") if isinstance(parsed, dict) else None) or r.text
            err = str(err).strip()[:300]
            if "does not support tools" in err.lower():
                raise AgentError(
                    f"Model '{self.config['model']}' does not support tool calling ({err}). "
                    "Pick a tool-capable model such as qwen2.5-coder or qwen3-coder in config.json."
                )
            raise AgentError(f"Ollama returned HTTP {r.status_code}: {err}")

    def _report_stats(self, chunk):
        if not self.on_stats:
            return
        stats = {}
        ec, ed = chunk.get("eval_count"), chunk.get("eval_duration")
        if ec and ed:
            stats["gen_tokens"] = ec
            stats["gen_tps"] = round(ec / (ed / 1e9), 1)
        pc, pd = chunk.get("prompt_eval_count"), chunk.get("prompt_eval_duration")
        if pc and pd:
            stats["prompt_tokens"] = pc
            stats["prompt_tps"] = round(pc / (pd / 1e9), 1)
        if stats:
            self.on_stats(stats)

    def _call_model(self, messages, allow_tools=True):
        cfg = self.config
        payload = {
            "model": cfg["model"],
            "messages": self._fit(messages),
            "stream": True,
            "keep_alive": cfg["keep_alive"],
            "options": {
                "num_ctx": self.num_ctx,
                "temperature": cfg["temperature"],
                "num_predict": cfg["max_response_tokens"],
            },
        }
        if allow_tools:
            payload["tools"] = toolmod.schemas()
        if "think" in cfg:  # optional: set "think": false in config.json for Qwen3-style thinking models
            payload["think"] = cfg["think"]
        names = {s["function"]["name"] for s in toolmod.schemas()}
        content = ""
        emitted = 0
        state = "wait" if allow_tools else "emit"
        native_calls = []
        try:
            with requests.post(self._url("/api/chat"), json=payload, stream=True,
                               timeout=(10, 600)) as r:
                self._check_status(r)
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
                        content += delta
                        if state == "wait":
                            state = _classify(content)
                        if state == "emit":
                            self._emit(content[emitted:])
                            emitted = len(content)
                    if msg.get("tool_calls"):
                        native_calls.extend(msg["tool_calls"])
                    if chunk.get("done"):
                        self._report_stats(chunk)
        except requests.ConnectionError:
            raise AgentError(
                f"Could not reach Ollama at {cfg['ollama_url']}. Is it running? Try: ollama serve"
            )
        except requests.Timeout:
            raise AgentError("Ollama took too long to respond. A big model may still be loading; try again.")
        except requests.RequestException as e:
            raise AgentError(f"Request to Ollama failed: {e}")

        calls = []
        if native_calls and allow_tools:
            calls = _normalize_calls(native_calls)
            self._emit(content[emitted:])
        elif allow_tools and state != "emit":
            parsed, remainder = parse_text_tool_calls(content, names)
            if parsed:
                calls = _normalize_calls(parsed)
                content = remainder
                self._emit(remainder)
            else:
                self._emit(content[emitted:])
        reply = {"role": "assistant", "content": content}
        if calls:
            reply["tool_calls"] = calls
        return reply

    # ---- running tools

    def _execute(self, call, seen):
        fn = call.get("function") or {}
        name = fn.get("name", "")
        args = _parse_args(fn.get("arguments"))

        if self.on_tool:
            summary = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in list(args.items())[:3])
            self.on_tool(name, summary)

        key = (name, json.dumps(args, sort_keys=True, default=str))
        if name in toolmod.READ_ONLY:
            if key in seen:
                return name, DUPLICATE_NOTE
            seen.add(key)
        elif name in toolmod.MUTATING:
            seen.clear()  # state changed, so re-reading is legitimate again

        ctx = toolmod.ToolContext(
            workdir=self.config["workdir"],
            ask_permission=self.ask_permission,
            allow_commands=self.allow_commands,
            allow_writes=self.allow_writes,
            restrict_writes=self.config["restrict_writes_to_workdir"],
            blocked=self.config["blocked_commands"],
        )
        result = toolmod.dispatch(name, args, ctx)
        if name == "read_file":
            result = self._read_guard(args, result)
        elif name in toolmod.MUTATING:
            if name == "run_command":
                self._chunk_reads.clear()   # a command may change any file
            else:
                self._chunk_reads.pop(str(args.get("path") or ""), None)  # edited file: old ranges are stale
        return name, toolmod.clip(result, toolmod.MAX_OUTPUT)
