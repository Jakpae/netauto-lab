#!/bin/sh
set -eu

ip addr add 10.200.0.14/24 dev eth1
ip route replace default via 10.200.0.1 dev eth1
