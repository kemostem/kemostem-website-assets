#!/usr/bin/env bash
# One-time setup for mini-coder (Linux / macOS).
set -e
cd "$(dirname "$0")"

echo "==> Checking Python..."
python3 --version

echo "==> Installing Ollama (skips if already installed)..."
if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
else
  echo "    Ollama already installed."
fi

echo "==> Pulling the model (this downloads ~2 GB once)..."
ollama pull qwen2.5-coder:3b

echo "==> Creating Python virtualenv and installing dependencies..."
python3 -m venv .venv
./.venv/bin/pip install --quiet --upgrade pip
./.venv/bin/pip install --quiet -r requirements.txt

cat <<'DONE'

Setup complete! To run mini-coder:

  1. Make sure Ollama is running:      ollama serve   (usually starts automatically)
  2. Terminal version:                 ./.venv/bin/python cli.py
  3. Web UI version:                   ./.venv/bin/python server.py
                                       then open http://localhost:7860

Want a smarter (but slower) model? Edit config.json and set
"model": "qwen2.5-coder:7b" after running: ollama pull qwen2.5-coder:7b
DONE
