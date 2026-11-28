#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

python_bin="${LEITSTAND_SIM_PYTHON:-$root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  printf '%s\n' 'Python-Umgebung fehlt. Siehe leitstand/docs/DEMO.md.' >&2
  exit 1
fi
exec "$python_bin" tools/mujoco_web.py serve "$@"
