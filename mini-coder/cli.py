"""Terminal interface for mini-coder.

Usage: python cli.py [project_dir]
The assistant works inside project_dir (default: the folder you launch it from).
"""
import json
import os
import sys

from agent import Agent, AgentError, ensure_workspace, load_config
import tools as toolmod


def _history_path(workdir):
    folder = os.path.join(os.path.abspath(workdir), ".mini-coder")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "history.json")


def save_history(workdir, history):
    try:
        path = _history_path(workdir)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(history, fh)
        os.replace(path + ".tmp", path)  # atomic: a crash never leaves a half-written file
    except OSError:
        pass


def load_history(workdir):
    try:
        with open(_history_path(workdir), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def out(text):
    # Flush every chunk so tokens appear as they are generated instead of in bursts.
    sys.stdout.write(text)
    sys.stdout.flush()


def confirm(description):
    try:
        ans = input(f"\n[permission] {description} - allow? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return ans in ("y", "yes")


def main():
    config = load_config()
    if len(sys.argv) > 1:
        config["workdir"] = sys.argv[1]
    ensure_workspace(config)
    print(f"mini-coder | model: {config['model']} (local via Ollama) | folder: {config['workdir']}")
    print("Type /tools for tool list, /reset to clear memory, exit to quit.\n")

    history = load_history(config["workdir"])
    if history:
        print(f"(resumed previous conversation: {len(history)} messages; /reset to start fresh)\n")
    last_stats = {}

    def set_stats(s):
        last_stats.clear()
        last_stats.update(s)

    while True:
        try:
            user = input("You > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user:
            continue
        if user.lower() in ("exit", "quit"):
            break
        if user == "/reset":
            history = []
            save_history(config["workdir"], history)
            print("Memory cleared.")
            continue
        if user == "/tools":
            for s in toolmod.schemas():
                print(f"  {s['function']['name']}: {s['function']['description']}")
            continue

        history.append({"role": "user", "content": user})
        last_stats.clear()
        agent = Agent(
            config,
            ask_permission=confirm,
            on_delta=out,
            on_tool=lambda name, args: print(f"\n  [tool] {name}({args})"),
            on_stats=set_stats,
            on_status=lambda t: print(f"\n  [{t}]"),
        )
        print("\nAssistant > ", end="", flush=True)
        try:
            _reply, new = agent.chat(history)
        except AgentError as e:
            print(f"\n[error] {e}")
            history.pop()
            continue
        except KeyboardInterrupt:
            print("\n[interrupted]")
            history.pop()
            continue
        print()
        if last_stats.get("gen_tps"):
            print(f"  ({last_stats['gen_tps']} tok/s generating, "
                  f"{last_stats.get('prompt_tokens', '?')} prompt tokens processed)")
        history.extend(new)
        save_history(config["workdir"], history)


if __name__ == "__main__":
    main()
