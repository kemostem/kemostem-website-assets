# mini-coder

A fully-local, private mini AI coding assistant for your PC. Runs a small open
coding model through [Ollama](https://ollama.com) and gives it tools so it can
explore your files, search code, edit files, run shell commands, and fetch web
pages - using a tool only when it decides it needs to.

Two interfaces over the same agent:

- **`cli.py`** - terminal chat with streaming replies and per-action permission prompts
- **`server.py`** - local web UI at http://localhost:7860

Everything stays on your machine. No API keys, no cloud.

## Requirements

- Python 3.9+ (Linux/macOS; on Windows see the note below)
- Ollama
- RAM: ~19 GB for the default `qwen3-coder:30b` (a 32 GB machine is comfortable). On smaller
  machines set `"model": "qwen2.5-coder:3b"` in `config.json` — it needs only ~3 GB.

## Quickstart

```bash
./install.sh                              # installs Ollama + the model in config.json + Python deps
./.venv/bin/python cli.py ~/my-project    # terminal version, working inside ~/my-project
./.venv/bin/python server.py              # web UI -> http://localhost:7860
```

The assistant works inside a **working folder**: for the CLI that is the folder you
pass as an argument (or the one you launch from); for the web UI it is `"workdir"`
in `config.json` — by default `workspace/` inside the mini-coder folder, so the agent
never sees its own program files. Files outside it can be read but not written (see Safety).

## Choosing a model (speed vs. quality)

Change `"model"` in `config.json`, after running the matching `ollama pull`.

| Model | Pull command | Size / RAM | Notes |
|---|---|---|---|
| `qwen3-coder:30b` (default) | `ollama pull qwen3-coder:30b` | ~19 GB | **Best fit for a 32 GB machine.** A mixture-of-experts model: 30B parameters in total but only ~3B active per token, so it generates at a speed closer to a small model than to a dense 30B. Reported as reliable at tool calling. Leaves ~13 GB for everything else, so close heavy apps. |
| `qwen2.5-coder:7b` | `ollama pull qwen2.5-coder:7b` | ~5 GB | Middle option for 8-16 GB machines: noticeably better answers than 3b, roughly half the speed of 3b. |
| `qwen2.5-coder:3b` | `ollama pull qwen2.5-coder:3b` | ~2 GB | Fallback for small machines. Fastest, weakest at tool use and multi-step tasks. |

Speeds depend heavily on your CPU. Run any model and look at the tok/s figure the
app prints (CLI: under each reply, web UI: top bar) to see what you actually get.

If you use a Qwen3-style "thinking" model, add `"think": false` to `config.json`
for much faster replies (leave it out for models that don't support thinking).

## Settings (`config.json`)

| Key | Default | What it does |
|---|---|---|
| `model` | `qwen3-coder:30b` | Which Ollama model to use |
| `num_ctx` | `16384` | Context window in tokens. Bigger remembers more but is slower and uses more RAM. Ollama's own default is small and silently cuts off long prompts. |
| `keep_alive` | `"30m"` | How long Ollama keeps the model loaded after a reply. Ollama's default of 5 min means a slow reload after a break. |
| `temperature` | `0.2` | Lower = more reliable tool calls and code |
| `max_response_tokens` | `4096` | Stops runaway/repeating generations |
| `memory_prompt_chars` | `1500` | How much of the newest long-term notes is placed in the system prompt automatically (0 = off). |
| `note_examples_file` | `NOTE_EXAMPLES.md` | Good/bad note examples shown to the model so it writes useful memories; set to `""` to disable. |
| `max_tool_rounds` | `8` | Max tool calls chained in one turn |
| `workdir` | `"workspace"` | Folder the web UI works in. Keep it separate from the mini-coder folder itself, or the agent will mistake its own code for your project. |
| `restrict_writes_to_workdir` | `true` | Refuse writes/edits outside the working folder |
| `blocked_commands` | list | Shell commands that are always refused |

## Memory

Four layers, all on your disk:

1. **Context window** (`num_ctx`, default 16384 tokens) — the live conversation.
   Bigger remembers more but processes prompts slower on CPU; 16384 is a good
   CPU sweet spot. Ollama caches the unchanged prefix of the prompt, so normal
   back-and-forth stays fast even when the window is large.
2. **Auto-compaction** — when the conversation outgrows the window, the model
   first writes a summary of the oldest turns and keeps that summary in the
   conversation, instead of silently forgetting them.
3. **Long-term memory** (`remember` / `recall` tools) — durable notes saved to
   `memory/NOTES.md` in the working folder: preferences, decisions, gotchas.
   Unlimited size, survives restarts, and you can edit the file yourself. The newest
   notes are put in the system prompt automatically; `recall` with a query searches
   all of them, best match first (filler words ignored, topic words weigh most).
   Duplicate notes are skipped. Long files are memorized **in sections** — the agent
   saves one note per chunk with its line range — and `recall` returns the exact
   range to read, so a follow-up task reads one section instead of the whole file.
   `NOTE_EXAMPLES.md` (next to the code) shows the model several good and bad note
   examples; edit it to steer how it writes notes.
4. **Session persistence** — conversations are saved automatically
   (CLI: `.mini-coder/history.json` in the project folder; web UI:
   `.mini-coder/sessions.json`) and resume on restart. `/reset` or "New chat"
   wipes them.

Tip: set the environment variable `OLLAMA_KV_CACHE_TYPE=q8_0` before starting
`ollama serve` to halve context RAM with negligible quality loss — useful with
large `num_ctx` values.

## Coding rules (`RULES.md`)

The assistant automatically follows the coding rules in `RULES.md` (next to
`agent.py`) in every conversation — you don't have to repeat them. Edit that file to
change the rules; set `"rules_file": ""` in `config.json` to turn them off.

## Attaching files (web UI)

Click the 📎 button (or drag files onto the chat) to attach up to 5 text files per
message. They are saved to `uploads/` inside the working folder and the assistant
is told where they are. Small files (under ~4 KB) are pasted straight into the message; bigger ones are read in pieces with `read_file`/`search_code` (the model is told the line count). Raw paste of
text straight into the message box works too — the assistant just sees it in the
message.

## What it can do

| Tool | What it does | Permission? |
|---|---|---|
| `list_dir` | list a directory (hides `.git`, `node_modules`, ...) | no |
| `read_file` | read a file with line numbers; tells the model where to continue if it is long | no |
| `search_code` | regex search across files | no |
| `edit_file` | replace one exact piece of text in a file (fast, safe small edits) | **yes** |
| `write_file` | create a new file or fully overwrite one | **yes** |
| `run_command` | run a shell command (git, tests, pip...) | **yes** |
| `fetch_url` | fetch a web page (HTML is converted to readable text) or API | no |

## Safety

- **CLI:** `write_file`, `edit_file` and `run_command` always ask `y/N` first.
- **Web UI:** nothing can be changed unless you tick **file edits** and/or **shell commands** in the header (both are off by default). Ticking them is the consent.
- Writes outside the working folder are refused (`restrict_writes_to_workdir`).
- `blocked_commands` hard-blocks obviously destructive commands. It is a safety net, not a security boundary: a determined command can get around string matching, so keep reading the permission prompts.
- The web server binds to `127.0.0.1` only - nothing is reachable from the network.
- Output sizes are capped and commands have a 120 s timeout and no stdin.
- `fetch_url` can reach any address your machine can, including local services. Only ask it to fetch things you trust.

## How it stays fast and accurate

- The prompt is kept inside the context window: old tool outputs are shortened first (no model call), then the oldest turns are summarized while recent turns stay word-for-word. If a summary ever fails, nothing is erased.
- Compaction brings the chat down to ~55% of the window, so it does not re-run every turn. The web UI shows "Compacting older conversation..." while it happens.
- `RULES.md` is deliberately short: every character of it is re-read by the model on a cold start.
- Tool results go back to the model as plain text (no JSON wrapper), which saves tokens and is easier for small models to read.
- Small models sometimes print a tool call as text instead of using the tool API. That is detected and run as a real tool call, and the raw JSON is never shown to you.
- The same read-only call can't be repeated in a loop; the model is told to use the earlier result.

## Testing

```bash
./.venv/bin/python -m unittest discover -s tests
```

The tests use a scripted fake Ollama, so they need no model and run in about a second.
They cover the tools, the agent loop, the web server and the terminal app.

## Adding your own tools

Add a schema to `SCHEMAS` and an implementation to `IMPLEMENTATIONS` in `tools.py`
(and add its name to `READ_ONLY` or `MUTATING`). The model discovers it automatically next turn.

```python
{
    "type": "function",
    "function": {
        "name": "git_status",
        "description": "Show git status of the current project.",
        "parameters": {"type": "object", "properties": {}},
    },
},
```

```python
def _git_status(ctx):
    return _run_command(ctx, "git status --short")
```

## Windows note

Install [Ollama for Windows](https://ollama.com/download), then instead of `install.sh`:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
ollama pull qwen3-coder:30b
python cli.py C:\path\to\project     # or: python server.py
```

## Files

- `agent.py` - the agent loop (streams from Ollama, runs tools, keeps the prompt in budget)
- `tools.py` - tool schemas + implementations (extend here)
- `cli.py` / `server.py` + `static/index.html` - the two interfaces
- `config.json` - model, speed/quality settings, safety settings
- `tests/` - fake Ollama (`tests/fake_ollama.py`) + test suite
