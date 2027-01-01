#!/usr/bin/env sh
# One-line install for macOS and Linux: PHLASMA in its own folder, the icon that opens it, and its tools in your LLM clients.
#   sh install.sh               install, or upgrade what is there
#   sh install.sh --dry-run     say what it would do
#   sh install.sh --uninstall   take away what it made (your runs in ~/.phlasma/app-data stay)
# PHLASMA_HOME: the folder to install in. PHLASMA_SOURCE: what to install (a wheel or a checkout) instead of the repo.
set -eu
DIR="${PHLASMA_HOME:-$HOME/.phlasma/app}"
SRC="${PHLASMA_SOURCE:-git+https://github.com/alicanrowe/phlasma-studio}"
LINK="$HOME/.local/bin/phlasma"
DRY=""; UN=""
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --uninstall) UN=1 ;;
    *) echo "Unknown option $a. Use --dry-run or --uninstall."; exit 2 ;;
  esac
done
ours() { [ -f "$DIR/pyvenv.cfg" ] && [ -f "$DIR/.phlasma-install" ]; }

if [ -n "$UN" ]; then
  if ! ours; then echo "PHLASMA is not installed in $DIR."; exit 0; fi
  if [ -n "$DRY" ]; then
    [ ! -x "$DIR/bin/phlasma" ] || "$DIR/bin/phlasma" install --uninstall --dry-run
    echo "Would remove $DIR and $LINK. Your runs stay."
    exit 0
  fi
  if [ -x "$DIR/bin/phlasma" ]; then
    "$DIR/bin/phlasma" app --stop 2>/dev/null || true
    "$DIR/bin/phlasma" install --uninstall || echo "This install is damaged, so its icon and its entries in your LLM clients may still be there."
  fi
  [ "$(readlink "$LINK" 2>/dev/null)" != "$DIR/bin/phlasma" ] || rm -f "$LINK"
  # the marks that say it is ours go last, so an interrupted removal can be run again
  find "$DIR" -mindepth 1 -maxdepth 1 ! -name pyvenv.cfg ! -name .phlasma-install -exec rm -rf {} +
  rm -rf "$DIR"
  echo "PHLASMA is removed. Your runs are still in ${PHLASMA_APP_HOME:-$HOME/.phlasma/app-data}."
  exit 0
fi

PY=""
for p in python3 python3.13 python3.12 python3.11; do
  if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
  echo "PHLASMA needs Python 3.11 or newer: install it from https://www.python.org/downloads/ (on Ubuntu: sudo apt install python3 python3-venv) and run this again."
  exit 1
fi
if [ -d "$DIR" ] && [ -n "$(ls -A "$DIR")" ] && [ ! -f "$DIR/pyvenv.cfg" ]; then
  echo "$DIR already holds something else. Move it, or set PHLASMA_HOME to another folder."
  exit 1
fi
if [ -n "$DRY" ]; then
  echo "Would install PHLASMA with $("$PY" --version) in $DIR, link it as $LINK, add the icon that opens it and register its tools."
  exit 0
fi
"$PY" -c 'import ensurepip, venv' 2>/dev/null || { echo "This Python can't make its own folder for PHLASMA: run sudo apt install python3-venv and try again."; exit 1; }
"$PY" -m venv "$DIR"
touch "$DIR/.phlasma-install"
"$DIR/bin/python" -m pip install --quiet --upgrade pip
echo "Installing PHLASMA. This takes a few minutes."
"$DIR/bin/python" -m pip install --quiet --upgrade "phlasma-studio[app,cad,robot,sign] @ $SRC"
# pip keeps what it has while the version number is the same, so an upgrade puts PHLASMA itself in again
"$DIR/bin/python" -m pip install --quiet --force-reinstall --no-deps "phlasma-studio @ $SRC"
mkdir -p "$HOME/.local/bin"
if [ ! -e "$LINK" ] || [ -L "$LINK" ]; then ln -sf "$DIR/bin/phlasma" "$LINK"; fi
"$DIR/bin/phlasma" install > "$DIR/install.json"  # what it registered and where
echo "PHLASMA is installed. Open it from your applications, or run: $LINK app"
echo "If it was open during this upgrade, run $LINK app --stop and open it again."
echo "Your LLM client can use it too: tell it to start with phlasma_help."
