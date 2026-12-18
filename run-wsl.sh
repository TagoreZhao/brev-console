#!/bin/sh
# Use Ubuntu's Python: it can import the system GTK bindings even inside Conda.
set -eu
cd "$(dirname "$0")/wsl"
exec /usr/bin/python3 -B -m brev_console "$@"
