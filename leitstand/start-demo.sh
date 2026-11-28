#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

desktop_bin=/Applications/Docker.app/Contents/Resources/bin
if ! command -v docker-credential-desktop >/dev/null && [[ -x "$desktop_bin/docker-credential-desktop" ]]; then
  export PATH="$desktop_bin:$PATH"
fi

exec docker compose up --build
