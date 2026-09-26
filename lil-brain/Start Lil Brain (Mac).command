#!/bin/bash
# Double-click this file to start Lil Brain on a Mac.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1 || ! python3 --version >/dev/null 2>&1; then
  echo ""
  echo "  Lil Brain needs Python 3 (free) to run."
  echo "  Opening the download page: install it, then double-click this file again."
  echo ""
  open "https://www.python.org/downloads/"
  read -r -p "Press Enter to close..."
  exit 1
fi
python3 make_shortcut.py --auto
python3 server.py "$@"
