#!/usr/bin/env bash
set -euo pipefail

# 배포된 랩에서 실행한다. 시간 제한에 닿으면 SIGTERM으로 먼저 정리한다.
dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ $# -gt 0 && $1 == --full ]]; then
    shift
    exec timeout --kill-after=10s 220s python3 "$dir/experiment.py" "$@"
fi
exec timeout --kill-after=10s 165s python3 "$dir/experiment.py" --quick "$@"
