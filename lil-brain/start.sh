#!/usr/bin/env bash
# Start Lil Brain on Linux (or any Mac/Linux terminal):  ./start.sh
cd "$(dirname "$0")" || exit 1
PY="$(command -v python3 || command -v python)"
if [ -z "$PY" ]; then
  echo "Lil Brain needs Python 3. Install it with your package manager (e.g. sudo apt install python3) and try again."
  exit 1
fi
"$PY" make_shortcut.py --auto
exec "$PY" server.py "$@"
