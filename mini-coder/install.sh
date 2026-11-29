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

MODEL=$(python3 -c "import json; print(json.load(open('config.json'))['model'])")
echo "==> Pulling the model from config.json: $MODEL (downloads once)..."
ollama pull "$MODEL"

echo "==> Creating Python virtualenv and installing dependencies..."
python3 -m venv .venv
./.venv/bin/pip install --quiet --upgrade pip
./.venv/bin/pip install --quiet -r requirements.txt

cat <<'DONE'

Setup complete! To run mini-coder:

  1. Make sure Ollama is running:      ollama serve   (usually starts automatically)
  2. Terminal version:                 ./.venv/bin/python cli.py [project_folder]
  3. Web UI version:                   ./.venv/bin/python server.py
                                       then open http://localhost:7860

Low on RAM? Edit "model" in config.json to qwen2.5-coder:3b after:
ollama pull qwen2.5-coder:3b   (see README.md, "Choosing a model").
DONE
