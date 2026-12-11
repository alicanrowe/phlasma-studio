#!/usr/bin/env sh
# one-line install for macOS and Linux: private venv, phlasma with the CAD and robot kits, MCP registration.
set -e
DIR="${PHLASMA_HOME:-$HOME/.phlasma/app}"
python3 -m venv "$DIR"
"$DIR/bin/pip" install --upgrade pip
"$DIR/bin/pip" install "phlasma-studio[cad,robot,sign] @ git+https://github.com/alicanrowe/phlasma-studio"
mkdir -p "$HOME/.local/bin" && ln -sf "$DIR/bin/phlasma" "$HOME/.local/bin/phlasma"
"$DIR/bin/phlasma" install
echo "phlasma installed. Open your LLM client and tell it to use the phlasma tools (start with phlasma_help)."
