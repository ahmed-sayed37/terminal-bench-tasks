#!/bin/bash
set -euo pipefail

cp "$(dirname "$0")/find_ghosts.py" /app/find_ghosts.py
python3 /app/find_ghosts.py /app/days/2026-11-27 | wc -l
