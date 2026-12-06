#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -f .venv/nh-photo-ready ]; then
  interpreter=python3
  bundled="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
  if ! python3 -V >/dev/null 2>&1 && [ -x "$bundled" ]; then interpreter="$bundled"; fi
  "$interpreter" -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
  touch .venv/nh-photo-ready
fi
exec .venv/bin/python viewer.py
