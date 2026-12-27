#!/usr/bin/env bash
set -euo pipefail

run() {
    local node=$1
    shift
    timeout 8 docker exec "clab-bgp-$node" "$@"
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

full() {
    run "$1" vtysh -c 'show ip ospf neighbor' |
        awk -v id="$2" '$1 == id && $3 ~ /^Full\// {ok=1} END {exit !ok}'
}

# 중간에 실패하거나 Ctrl+C로 중단해도 시험 중인 포트를 다시 올린다.
cut_port=
restore() {
    if [[ -n $cut_port ]]; then
        run r2 ip link set "$cut_port" up || { echo "[실패] r2 $cut_port 복구" >&2; exit 1; }
        cut_port=
    fi
}
trap restore EXIT
trap 'exit 1' INT TERM HUP

cut_link() {
    cut_port=$1
    run r2 ip link set "$cut_port" down || { echo "[실패] r2 $cut_port 차단" >&2; exit 1; }
}

established() {
    local neighbor
    neighbor=$(run "$1" vtysh -c "show bgp neighbors $2") || return 1
    [[ $neighbor == *"remote AS $3, local AS $4,"* && $neighbor == *'BGP state = Established,'* ]]
}

policy() {
    run r1 vtysh -c 'show bgp ipv4 unicast 10.200.0.0/24' |
        grep -F 'localpref 200, valid, internal, best' >/dev/null || return 1
    for net in 10.10.10.0/24 10.10.20.0/24; do
        run r3 vtysh -c "show bgp ipv4 unicast $net" |
            grep -E '^ +65001 65001 65001 *$' >/dev/null || return 1
    done
}

# 왕복 통신이 돼도 가는 길과 오는 길이 다를 수 있어 양쪽에서 추적한다.
traffic() {
    local stage=$1 out=$2 back=$3 host ip gw
    for host in h1 h2 h3; do
        case $host in
            h1) ip=10.10.10.11; gw=10.10.10.1 ;;
            h2) ip=10.10.20.12; gw=10.10.20.1 ;;
            h3) ip=10.10.10.13; gw=10.10.10.1 ;;
        esac
        check 30 "$stage $host → h4 ping" ping_ok "$host" 10.200.0.14
        check 15 "$stage $host → h4 ($out)" path_is "$host" 10.200.0.14 "$gw $out 10.200.0.14"
        check 15 "$stage h4 → $host ($back)" path_is h4 "$ip" "10.200.0.1 $back $ip"
    done
}

check 45 'r1 → r2 OSPF FULL' full r1 2.2.2.2
check 15 'r2 → r1 OSPF FULL' full r2 1.1.1.1
check 45 'r1–r2 iBGP Established' established r1 2.2.2.2 65001 65001
check 30 'r1–r3 eBGP Established' established r1 10.0.13.2 65002 65001
check 30 'r2–r3 eBGP Established' established r2 10.0.23.2 65002 65001
check 30 'local-preference 200과 AS 65001 두 번 추가' policy
traffic '정상' '10.0.12.2 10.0.23.2' '10.0.23.1 10.0.12.1'
cut_link eth2
traffic 'r2–r3 장애' '10.0.13.2' '10.0.13.1'
restore
check 45 'r2–r3 eBGP 재연결' established r2 10.0.23.2 65002 65001
check 30 '복구 후 경로 정책' policy
traffic '복구' '10.0.12.2 10.0.23.2' '10.0.23.1 10.0.12.1'
