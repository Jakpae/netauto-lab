#!/usr/bin/env bash
set -euo pipefail

run() {
    local node=$1
    shift
    timeout 8 docker exec "clab-ospf-$node" "$@"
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
        sleep 0.2
    done
    echo "[통과] $label"
}

full() {
    run "$1" vtysh -c 'show ip ospf neighbor' |
        awk -v id="$2" '$1 == id && $3 ~ /^Full\// {ok=1} END {exit !ok}'
}

# 중간에 실패하거나 Ctrl+C로 중단해도 시험 중인 포트를 다시 올린다.
cut_port=
restore() {
    if [[ -n $cut_port ]]; then
        run r1 ip link set "$cut_port" up || { echo "[실패] r1 $cut_port 복구" >&2; exit 1; }
        cut_port=
    fi
}
trap restore EXIT
trap 'exit 1' INT TERM HUP

cut_link() {
    cut_port=$1
    run r1 ip link set "$cut_port" down || { echo "[실패] r1 $cut_port 차단" >&2; exit 1; }
}

inter_area() {
    run r2 vtysh -c 'show ip ospf route' |
        awk '$1 == "N" && $2 == "IA" && $3 == "3.3.3.3/32" {ok=1} END {exit !ok}'
}

reachable_via() {
    run r1 ip route get 3.3.3.3 | grep -F "via $1 dev " >/dev/null &&
        run r1 ping -I 1.1.1.1 -c 1 -W 1 3.3.3.3 >/dev/null
}

for router in 1 2 3; do
    for peer in 1 2 3; do
        if [[ $router != "$peer" ]]; then
            check 45 "r$router → r$peer OSPF FULL" full "r$router" "$peer.$peer.$peer.$peer"
        fi
    done
done
check 30 'r2에서 r3 루프백으로 영역 간 경로(N IA)' inter_area
check 15 'r1 → r3 직통 경로와 루프백 ping' reachable_via 10.0.13.2

start=$(date +%s%3N)
cut_link eth2
check 45 'r1 → r2 → r3 우회와 루프백 ping' reachable_via 10.0.12.2
echo "링크 차단 명령부터 우회 경로와 ping 확인까지 $(( $(date +%s%3N) - start )) ms"
restore
check 45 '복구 후 r1 → r3 OSPF FULL' full r1 3.3.3.3
check 30 '복구 후 r1 → r3 직통 경로와 루프백 ping' reachable_via 10.0.13.2
