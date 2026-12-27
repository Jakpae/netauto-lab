#!/bin/sh
set -eu

ip addr add 10.10.20.12/24 dev eth1
ip route replace default via 10.10.20.1 dev eth1
