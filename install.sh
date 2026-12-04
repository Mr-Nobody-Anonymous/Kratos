#!/usr/bin/env bash
set -euo pipefail
python3 -m pip install --no-deps -e "$(cd "$(dirname "$0")" && pwd)"
echo "Installed kratos-embodied. Run: kratos tools"
