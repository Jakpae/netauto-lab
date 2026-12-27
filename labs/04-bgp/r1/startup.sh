#!/bin/sh
set -eu

# VLAN마다 인터페이스를 만든다. 게이트웨이 주소는 FRR이 붙인다.
for vid in 10 20; do
    ip link add link eth3 name "eth3.$vid" type vlan id "$vid"
    ip link set "eth3.$vid" up
done
