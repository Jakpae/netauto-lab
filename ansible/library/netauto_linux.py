#!/usr/bin/python
"""리눅스 네트워크를 host_vars와 똑같이 맞추는 Ansible 모듈.

지금 상태를 ip, bridge, tc 명령으로 읽고 원하는 상태와 비교해서
다른 부분만 고친다. 고칠 것이 없으면 명령을 하나도 실행하지 않으므로
changed=0이 된다. 원하는 상태에 없는 주소, 경로, VLAN은 지운다.

관리망 인터페이스 eth0은 Containerlab 것이므로 기본 경로만 지우고 나머지는 두고,
주소는 건드리지 않는다.
IPv4만 다룬다.
"""
import ipaddress
import json

from ansible.module_utils.basic import AnsibleModule

DOCUMENTATION = r"""
module: netauto_linux
short_description: 인터페이스, VLAN 브리지, 주소, 경로를 원하는 상태로 맞춘다
description:
  - 장비 안에서 iproute2 명령으로 지금 상태를 읽고 다른 부분만 고친다.
options:
  interfaces:
    description: 인터페이스 목록 (name, addresses, vlan.parent, vlan.id)
    type: list
    elements: dict
    default: []
  bridge:
    description: VLAN 브리지 (name, priority, ports[name, access, trunk, cost]). 스위치가 아니면 비워 둔다.
    type: dict
    default: {}
  routes:
    description: 커널 정적 경로 목록 (dest, via)
    type: list
    elements: dict
    default: []
  forwarding:
    description: IPv4 패킷을 다른 인터페이스로 넘길지
    type: bool
    default: false
"""

EXAMPLES = r"""
- name: PC에 주소와 기본 경로 넣기
  netauto_linux:
    interfaces:
      - name: eth1
        addresses: [10.10.10.11/24]
    routes:
      - dest: default
        via: 10.10.10.1
"""

RETURN = r"""
commands:
  description: 상태를 맞추려고 실행한 명령 (check 모드에서는 실행할 명령)
  type: list
  returned: always
"""

MGMT = "eth0"
# 사람이 나중에 만들 수 있는 가상 인터페이스. 원하는 상태에 없으면 지운다.
VIRTUAL = ("vlan", "bridge", "dummy")
# 커널 STP의 표준 타이머(1/100초 단위)
BRIDGE_TIMERS = {"forward_delay": 1500, "hello_time": 200, "max_age": 2000}
# 10Gbps 링크의 STP 비용과 포트 우선순위의 커널 기본값
PORT_STP = {"cost": 2, "priority": 32}
FORWARD_FILE = "/proc/sys/net/ipv4/ip_forward"


class Linux:
    def __init__(self, module):
        self.module = module
        self.commands = []

    def read(self, *cmd):
        """상태를 JSON으로 읽는다."""
        out = self.module.run_command(list(cmd), check_rc=True)[1]
        return json.loads(out) if out.strip() else []

    def do(self, *cmd):
        """장비를 바꾸는 명령. 실행한 것은 모두 기록한다."""
        cmd = [str(c) for c in cmd]
        self.commands.append(" ".join(cmd))
        if not self.module.check_mode:
            self.module.run_command(cmd, check_rc=True)

    def links(self):
        # -d의 결과에는 가끔 빈 항목이 섞이므로 이름 있는 것만 쓴다
        return {
            link["ifname"]: link
            for link in self.read("ip", "-d", "-j", "link", "show")
            if link.get("ifname")
        }


def kind(link):
    return link.get("linkinfo", {}).get("info_kind")


def info(link):
    return link.get("linkinfo", {}).get("info_data", {})


def sync_links(lin, interfaces, bridge):
    """VLAN 서브인터페이스와 브리지를 만들고, 모르는 것은 지운다."""
    vlans = {i["name"]: i["vlan"] for i in interfaces if i.get("vlan")}
    for name, link in lin.links().items():
        if kind(link) not in VIRTUAL:
            continue
        if name in vlans:
            want = vlans[name]
            if (
                kind(link) == "vlan"
                and link.get("link") == want["parent"]
                and info(link).get("id") == int(want["id"])
                and info(link).get("protocol") == "802.1Q"
            ):
                continue
        elif name == bridge.get("name") and kind(link) == "bridge":
            continue
        lin.do("ip", "link", "del", "dev", name)

    links = lin.links()
    for name, want in vlans.items():
        if name not in links or name_deleted(lin, name):
            lin.do(
                "ip", "link", "add", "link", want["parent"],
                "name", name, "type", "vlan", "protocol", "802.1Q", "id", want["id"],
            )
    if bridge and bridge["name"] not in links:
        lin.do("ip", "link", "add", "name", bridge["name"], "type", "bridge")


def name_deleted(lin, name):
    """check 모드에서는 실제로 지우지 않으므로 기록을 보고 판단한다."""
    return "ip link del dev %s" % name in lin.commands


def sync_bridge(lin, bridge):
    """STP 값, 포트, 포트별 VLAN을 맞춘다."""
    if not bridge:
        return
    name = bridge["name"]
    ports = {p["name"]: p for p in bridge["ports"]}
    links = lin.links()

    want = dict(
        BRIDGE_TIMERS,
        stp_state=1,
        priority=int(bridge["priority"]),
        vlan_filtering=1,
        # 0: 새 포트에 VLAN 1을 저절로 넣지 않는다. 적어 준 VLAN만 통한다.
        vlan_default_pvid=0,
    )
    have = info(links.get(name, {}))
    for key, value in want.items():
        if have.get(key) != value:
            lin.do("ip", "link", "set", "dev", name, "type", "bridge", key, value)

    for port, link in links.items():
        if link.get("master") == name and port not in ports:
            lin.do("ip", "link", "set", "dev", port, "nomaster")
    for port in ports:
        if links.get(port, {}).get("master") != name:
            lin.do("ip", "link", "set", "dev", port, "master", name)

    links = lin.links()
    for port, p in ports.items():
        have = links.get(port, {}).get("linkinfo", {}).get("info_slave_data", {})
        # 비용을 적어 두면 포트를 붙인 순서와 상관없이 STP가 같은 포트를 막는다
        for key, value in dict(PORT_STP, cost=int(p.get("cost", PORT_STP["cost"]))).items():
            if have.get(key) != value:
                lin.do("ip", "link", "set", "dev", port, "type", "bridge_slave", key, value)

    # {포트: {VLAN 번호: 꼬리표 없이 다니는지}}
    have_vlans = {}
    for entry in lin.read("bridge", "-j", "vlan", "show"):
        for v in entry.get("vlans", []):
            for vid in range(v["vlan"], v.get("vlanEnd", v["vlan"]) + 1):
                flags = set(v.get("flags", []))
                have_vlans.setdefault(entry["ifname"], {})[vid] = flags
    want_vlans = {name: {}}
    for port, p in ports.items():
        if "access" in p:
            want_vlans[port] = {int(p["access"]): {"PVID", "Egress Untagged"}}
        else:
            want_vlans[port] = {int(v): set() for v in p["trunk"]}
    for port, wanted in want_vlans.items():
        owner = ["self"] if port == name else []
        current = have_vlans.get(port, {})
        for vid, flags in current.items():
            if wanted.get(vid) != flags:
                lin.do("bridge", "vlan", "del", "dev", port, "vid", vid, *owner)
        for vid, flags in wanted.items():
            if current.get(vid) != flags:
                tag = ["pvid", "untagged"] if flags else []
                lin.do("bridge", "vlan", "add", "dev", port, "vid", vid, *tag)


def sync_up(lin, interfaces, bridge):
    """쓰는 인터페이스를 켜고, 일부러 넣은 지연과 손실(netem 등)을 뺀다."""
    names = [i["name"] for i in interfaces]
    if bridge:
        names += [p["name"] for p in bridge["ports"]] + [bridge["name"]]
    links = lin.links()
    for name in names:
        if "UP" not in links.get(name, {}).get("flags", []):
            lin.do("ip", "link", "set", "dev", name, "up")
    for q in lin.read("tc", "-j", "qdisc", "show"):
        # handle "0:"은 커널이 붙인 기본 큐다. 사람이 넣은 것만 지운다.
        if q.get("dev") in names and q.get("root") and q.get("handle") != "0:":
            lin.do("tc", "qdisc", "del", "dev", q["dev"], "root")


def read_addresses(lin):
    """{인터페이스: 주소 목록}. secondary 주소를 앞에 둔다."""
    have = {}
    for link in lin.read("ip", "-4", "-j", "addr", "show"):
        if link.get("ifname"):
            found = [a for a in link.get("addr_info", []) if a.get("scope") == "global"]
            found.sort(key=lambda a: not a.get("secondary"))
            have[link["ifname"]] = ["%s/%s" % (a["local"], a["prefixlen"]) for a in found]
    return have


def subnet(address):
    return ipaddress.ip_interface(u"%s" % address).network


def sync_addresses(lin, interfaces):
    want = {i["name"]: list(i.get("addresses") or []) for i in interfaces}
    have = read_addresses(lin)
    deleted = set()
    # secondary부터 지워야 primary와 함께 이미 사라진 주소를 또 지우지 않는다
    for name, addresses in have.items():
        if name == MGMT:
            continue
        for a in addresses:
            if a not in want.get(name, []):
                lin.do("ip", "addr", "del", a, "dev", name)
                deleted.add((name, subnet(a)))
    # primary를 지우면 같은 대역의 secondary(원하는 주소일 수 있다)도 사라진다.
    # 그래서 다시 읽는다. check 모드는 지우지 않으므로 사라진다고 치고 계산한다.
    if not lin.module.check_mode:
        have = read_addresses(lin)
    else:
        have = {
            name: [a for a in addresses if (name, subnet(a)) not in deleted]
            for name, addresses in have.items()
        }
    for name, addresses in want.items():
        for a in addresses:
            if a not in have.get(name, []):
                lin.do("ip", "addr", "add", a, "dev", name)


def sync_routes(lin, routes):
    """사람이 넣은 정적 경로만 본다. FRR이 넣은 경로는 번호가 달라 그대로 둔다."""
    want = {(r["dest"], r["via"]) for r in routes}
    seen = set()
    for r in lin.read("ip", "-4", "-N", "-d", "-j", "route", "show"):
        # 3은 boot(ip route add의 기본값, 도커의 기본 경로도 이것), 4는 static
        proto = str(r.get("protocol", "3"))
        if proto not in ("3", "4"):
            continue
        # 관리망으로 가는 경로는 기본 경로만 지운다
        if r.get("dev") == MGMT and r["dst"] != "default":
            continue
        key = (r["dst"], r.get("gateway"))
        if key in want and r.get("dev") != MGMT and "metric" not in r:
            seen.add(key)
            continue
        cmd = ["ip", "route", "del"]
        # -N이면 종류도 번호로 나온다. 1은 보통 경로(unicast)다.
        if str(r.get("type", "1")) not in ("1", "unicast"):
            cmd.append(r["type"])
        # 종류(proto), metric, 다음 홉까지 적어야 옆의 다른 경로가 지워지지 않는다
        cmd += [r["dst"], "proto", proto]
        if "metric" in r:
            cmd += ["metric", r["metric"]]
        # 다음 홉이 여러 개(ECMP)면 nexthops에 들어 있다
        for hop in r.get("nexthops") or [r]:
            if "nexthops" in r:
                cmd.append("nexthop")
            if hop.get("gateway"):
                cmd += ["via", hop["gateway"]]
            if hop.get("dev"):
                cmd += ["dev", hop["dev"]]
        lin.do(*cmd)
    for dest, via in sorted(want - seen):
        lin.do("ip", "route", "add", dest, "via", via)


def sync_forwarding(lin, enabled):
    want = "1" if enabled else "0"
    with open(FORWARD_FILE) as f:
        if f.read().strip() != want:
            lin.do("sysctl", "-w", "net.ipv4.ip_forward=" + want)


def main():
    module = AnsibleModule(
        argument_spec={
            "interfaces": {"type": "list", "elements": "dict", "default": []},
            "bridge": {"type": "dict", "default": {}},
            "routes": {"type": "list", "elements": "dict", "default": []},
            "forwarding": {"type": "bool", "default": False},
        },
        supports_check_mode=True,
    )
    p = module.params
    lin = Linux(module)
    sync_links(lin, p["interfaces"], p["bridge"])
    sync_bridge(lin, p["bridge"])
    sync_up(lin, p["interfaces"], p["bridge"])
    sync_addresses(lin, p["interfaces"])
    sync_routes(lin, p["routes"])
    sync_forwarding(lin, p["forwarding"])

    result = {"changed": bool(lin.commands), "commands": lin.commands}
    if lin.commands:
        result["diff"] = {"prepared": "\n".join(lin.commands) + "\n"}
    module.exit_json(**result)


if __name__ == "__main__":
    main()
