# mini-coder

A fully-local, private mini AI coding assistant for your PC. Runs a small open
coding model through [Ollama](https://ollama.com) and gives it tools so it can
explore your files, search code, edit files, run shell commands, and fetch web
pages — using a tool only when it decides it needs to.

Comes with two interfaces over the same agent:

- **`cli.py`** — terminal chat with streaming replies and per-action permission prompts
- **`server.py`** — local web UI (ChatGPT-style) at http://localhost:7860

Everything stays on your machine. No API keys, no cloud.

## Requirements

- Python 3.9+ (Linux/macOS; on Windows see note below)
- 32 GB RAM is plenty — models run on CPU
- ~2 GB disk for the default model

## Quickstart

```bash
./install.sh          # installs Ollama + model + Python deps
./.venv/bin/python cli.py      # terminal version
./.venv/bin/python server.py   # web UI -> http://localhost:7860
```

## Choosing a model (speed vs. quality, CPU)

| Model (`config.json` → `"model"`) | Pull command | Speed on CPU | Quality |
|---|---|---|---|
| `qwen2.5-coder:3b` (default) | `ollama pull qwen2.5-coder:3b` | ~15–25 tok/s | good |
| `qwen2.5-coder:7b` | `ollama pull qwen2.5-coder:7b` | ~6–12 tok/s | better |
| `qwen2.5-coder:14b` | `ollama pull qwen2.5-coder:14b` | ~2–5 tok/s | best of these |

With 32 GB RAM you can run any of these. Start with 3b; switch to 7b if you
want smarter answers and don't mind waiting.

## The tools it can use

| Tool | What it does | Permission? |
|---|---|---|
| `list_dir` | list a directory | no |
| `read_file` | read a file (with line numbers) | no |
| `search_code` | regex search across files | no |
| `write_file` | create/overwrite a file | **yes, always** |
| `run_command` | run a shell command (git, tests, pip...) | **yes** (CLI prompt / web UI toggle) |
| `fetch_url` | fetch a web page or API | no |

Safety layers:

- `write_file` and `run_command` always ask you first (CLI: y/N prompt; web UI:
  only when "allow shell commands" is checked).
- `blocked_commands` in `config.json` hard-blocks destructive commands
  (`rm -rf /`, `mkfs`, `dd`, ...).
- The web server binds to `127.0.0.1` only — nothing is reachable from the network.
- Tool output and file sizes are capped; commands have a 120 s timeout.

## Adding your own tools

Add a schema to `SCHEMAS` and an implementation to `IMPLEMENTATIONS` in
`tools.py`. That's it — the model discovers it automatically next turn.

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

Install [Ollama for Windows](https://ollama.com/download), then instead of
`install.sh`:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python cli.py        # or: python server.py
```

## Files

- `agent.py` — the agent loop (streams from Ollama, executes tool calls, loops)
- `tools.py` — tool schemas + implementations (extend here)
- `cli.py` / `server.py` + `static/index.html` — the two interfaces
- `config.json` — model, Ollama URL, blocklist, web port
