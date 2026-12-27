#!/bin/sh
set -eu

# 기본 VLAN을 없애고 sw1의 우선순위 값을 더 작게 해 루트로 정한다.
# 경로가 바뀌면 이전 포트에서 배운 MAC 주소가 빨리 사라지도록 5초만 보관한다.
ip link add br0 type bridge vlan_filtering 1 vlan_default_pvid 0 \
    stp_state 1 priority 8192 forward_delay 200 hello_time 100 max_age 600 ageing_time 500
ip link set br0 up
for port in eth1 eth2 eth3; do
    ip link set "$port" master br0
done

# 트렁크는 태그를 붙이고, 액세스 포트는 태그 없이 호스트와 통신한다.
for port in eth1 eth2; do
    bridge vlan add dev "$port" vid 10
    bridge vlan add dev "$port" vid 20
done
bridge vlan add dev eth3 vid 10 pvid untagged
# eth1 쪽 경로 비용을 낮춰 평소에는 eth2를 차단한다.
bridge link set dev eth1 cost 10
bridge link set dev eth2 cost 20
