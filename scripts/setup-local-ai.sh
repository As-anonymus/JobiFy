#!/bin/bash
# Optional: set up JobiFy's free local AI (private email drafts, answer matching, inbox sorting).
# Installs Ollama if it is missing (asks first), then downloads the two models JobiFy uses (about 3.6 GB).
# You can also download the models from the app: Profile > Email & AI > Local > Download models.
#
#   scripts/setup-local-ai.sh
set -u
WRITER="hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M"
EMBED="hf.co/ggml-org/embeddinggemma-300M-GGUF"

ask() {  # a yes/no question; no answer possible (not a terminal) means no
  [ -t 0 ] || return 1
  local a
  read -r -p "$1 [y/N] " a
  [ "$a" = "y" ] || [ "$a" = "Y" ]
}

find_ollama() {
  local p
  for p in "$(command -v ollama 2>/dev/null)" /Applications/Ollama.app/Contents/Resources/ollama \
           "$HOME/.local/bin/ollama" /usr/local/bin/ollama /opt/homebrew/bin/ollama; do
    if [ -n "$p" ] && [ -x "$p" ]; then echo "$p"; return 0; fi
  done
  return 1
}

if ! OLLAMA="$(find_ollama)"; then
  echo "Ollama (the free app that runs the local AI) isn't installed."
  if [ "$(uname)" = "Darwin" ]; then
    if ask "Download Ollama from ollama.com and put it in /Applications now?"; then
      tmp="$(mktemp -d)"
      if curl -fL --progress-bar -o "$tmp/Ollama.zip" https://ollama.com/download/Ollama-darwin.zip \
         && ditto -x -k "$tmp/Ollama.zip" /Applications; then
        open -a Ollama
      else
        echo "The download failed. Install it from https://ollama.com/download instead." >&2
      fi
      rm -rf "$tmp"
    fi
  elif ask "Install Ollama with its official script from ollama.com now?"; then
    curl -fsSL https://ollama.com/install.sh | sh
  fi
  if ! OLLAMA="$(find_ollama)"; then
    echo "Skipped. Install Ollama from https://ollama.com/download, open it, then run this script again."
    exit 0
  fi
fi

echo "Waiting for Ollama to start…"
for _ in $(seq 1 30); do
  curl -fs http://127.0.0.1:11434/api/tags >/dev/null && break
  sleep 1
done
if ! curl -fs http://127.0.0.1:11434/api/tags >/dev/null; then
  echo "Ollama isn't running. Open the Ollama app (or run: $OLLAMA serve), then run this script again." >&2
  exit 1
fi

"$OLLAMA" pull "$WRITER" && "$OLLAMA" pull "$EMBED" || { echo "A model download failed; run this script again to resume." >&2; exit 1; }
echo "Done. In JobiFy: Profile > Email & AI > Local."
