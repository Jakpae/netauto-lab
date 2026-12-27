#!/usr/bin/env bash
set -euo pipefail

run() {
    local node=$1
    shift
    timeout 8 docker exec "clab-basic-$node" "$@"
}

# 이웃 관계와 경로가 안정될 때까지 기다린다. 실패하면 다음 시험으로 넘어가지 않는다.
check() {
    local deadline=$((SECONDS + $1)) label=$2
    shift 2
    until "$@"; do
        if (( SECONDS >= deadline )); then
            echo "[실패] $label" >&2
            exit 1
        fi
        sleep 1
    done
    echo "[통과] $label"
}

ping_ok() {
    run "$1" ping -c 1 -W 1 "$2" >/dev/null
}

# 응답한 각 홉의 주소를 순서대로 비교한다. 별표(*)가 나오면 다시 검사한다.
path_is() {
    local hops
    hops=$(run "$1" traceroute -n -q 1 -w 1 -m 4 "$2" |
        awk '$1 ~ /^[0-9]+$/ {print $2}' | paste -sd ' ' -) || return 1
    [[ $hops == "$3" ]]
}

check 30 'h1 → h4 ping' ping_ok h1 10.200.0.14
check 10 'h4 → h1 ping' ping_ok h4 10.10.10.11
check 10 'h1 → r1 → r2 → r3 → h4' path_is h1 10.200.0.14 \
    '10.10.10.1 10.0.12.2 10.0.23.2 10.200.0.14'
check 10 'h4 → r3 → r2 → r1 → h1' path_is h4 10.10.10.11 \
    '10.200.0.1 10.0.23.1 10.0.12.1 10.10.10.11'
