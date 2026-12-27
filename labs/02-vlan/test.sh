#!/usr/bin/env bash
set -euo pipefail

run() {
    local node=$1
    shift
    timeout 8 docker exec "clab-vlan-$node" "$@"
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

# 중간에 실패하거나 Ctrl+C로 중단해도 시험 중인 포트를 다시 올린다.
cut_port=
restore() {
    if [[ -n $cut_port ]]; then
        run sw2 ip link set "$cut_port" up || { echo "[실패] sw2 $cut_port 복구" >&2; exit 1; }
        cut_port=
    fi
}
trap restore EXIT
trap 'exit 1' INT TERM HUP

cut_link() {
    cut_port=$1
    run sw2 ip link set "$cut_port" down || { echo "[실패] sw2 $cut_port 차단" >&2; exit 1; }
}

port_state() {
    run sw2 bridge link show dev "$1" | grep -F "state $2 " >/dev/null
}

normal_stp() {
    port_state eth1 forwarding && port_state eth2 blocking
}

tags() {
    local pid frames capture
    pid=$(docker inspect -f '{{.State.Pid}}' clab-vlan-sw1) || return 1
    # sw1의 네트워크 공간에서 r1 쪽 트렁크만 캡처한다.
    frames=$(
        sudo -n timeout 5 nsenter -t "$pid" -n tcpdump -enn -i eth1 -c 2 \
            'vlan and icmp and src host 10.10.10.11 and dst host 10.10.20.12' &
        capture=$!
        sleep 0.5
        run h1 ping -c 2 -W 1 10.10.20.12 >/dev/null
        wait "$capture"
    ) || return 1
    echo "$frames"
    [[ $frames == *'802.1Q'*'vlan 10,'*'802.1Q'*'vlan 20,'* ]]
}

if ! command -v tcpdump >/dev/null; then
    echo '[실패] 802.1Q 캡처에 필요한 tcpdump를 리눅스 호스트에 설치한다.' >&2
    exit 1
fi

check 30 'sw2 eth1 전달, eth2 차단' normal_stp
check 15 'VLAN 10 h1 → h3 ping' ping_ok h1 10.10.10.13
check 10 'h1 → h3 라우터 없이 연결' path_is h1 10.10.10.13 '10.10.10.13'
check 15 'VLAN 10 → VLAN 20 ping' ping_ok h1 10.10.20.12
check 10 'h1 → r1 → h2' path_is h1 10.10.20.12 '10.10.10.1 10.10.20.12'
check 10 'sw1–r1 트렁크의 802.1Q 태그 10, 20' tags

cut_link eth2
check 10 '차단된 링크를 끊어도 통신 유지' ping_ok h1 10.10.10.13
restore
check 20 '예비 링크 복구 후 다시 차단' normal_stp
cut_link eth1
check 20 '주 링크 장애 후 eth2 전달' port_state eth2 forwarding
check 10 '예비 링크로 h1 → h3 ping' ping_ok h1 10.10.10.13
restore
check 20 '주 링크 복구 후 원래 STP 상태' normal_stp
check 20 '복구 후 h1 → h3 ping' ping_ok h1 10.10.10.13
