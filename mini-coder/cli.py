"""Terminal interface for mini-coder."""
import json
import os
import sys

from agent import Agent, AgentError
import tools as toolmod


def load_config():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def confirm(description):
    try:
        ans = input(f"\n[permission] {description} — allow? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return ans in ("y", "yes")


def main():
    config = load_config()
    print(f"mini-coder | model: {config['model']} (local via Ollama)")
    print("Type /tools for tool list, /reset to clear memory, exit to quit.\n")

    history = []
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
            print("Memory cleared.")
            continue
        if user == "/tools":
            for s in toolmod.schemas():
                print(f"  {s['function']['name']}: {s['function']['description']}")
            continue

        history.append({"role": "user", "content": user})
        agent = Agent(
            config,
            ask_permission=confirm,
            on_delta=sys.stdout.write,
            on_tool=lambda name, args: print(f"\n  [tool] {name}({args})"),
        )
        print("\nAssistant > ", end="", flush=True)
        try:
            reply, new = agent.chat(history)
        except AgentError as e:
            print(f"\n[error] {e}")
            history.pop()
            continue
        except KeyboardInterrupt:
            print("\n[interrupted]")
            history.pop()
            continue
        assistants = [m for m in new if m.get("role") == "assistant"]
        if assistants and not assistants[-1].get("content"):
            print(reply, end="")
        print()
        history.extend(new)


if __name__ == "__main__":
    main()
