# ansible

최종 망(`topology/lab.clab.yml`, 이름 `netauto`)의 빈 장비 9대에 설정을 넣고, 백업하고, 확인한다.
설치 방법은 [docs/setup.md](../docs/setup.md)에 있다.

## 사용법

저장소 맨 위 폴더에서 실행한다.

```bash
make up       # 빈 장비 띄우기
make deploy   # host_vars대로 설정 넣기
make verify   # 설계대로 동작하는지 확인
make backup   # 장비 설정을 ansible/backups/<날짜-시각>/<장비>/에 저장
make down     # 내리기 (장비 설정도 지운다)
```

## 파일

| 경로 | 내용 |
|---|---|
| `inventory/hosts.yml` | 장비 목록: `routers`, `switches`, `pcs` |
| `inventory/host_vars/` | 장비별 IP, VLAN, OSPF, BGP. **설정 값은 여기에만 적는다** |
| `inventory/group_vars/` | 접속 방법, 기본값, 평소에 다녀야 하는 길(`verify_paths`) |
| `templates/frr.conf.j2` | 라우터 설정 틀 |
| `library/netauto_linux.py` | 리눅스의 주소, 경로, VLAN 브리지를 맞추는 모듈 |
| `playbooks/` | `deploy.yml`, `verify.yml`, `backup.yml` |

장비에는 SSH 대신 `docker exec`로 접속한다(`community.docker.docker`).

## deploy가 하는 일

1. 모든 장비: 인터페이스, VLAN 브리지와 커널 STP, 주소, 정적 경로를 맞춘다.
2. 라우터: `frr.conf`를 만들고, 돌고 있는 설정과 다른 줄만 `frr-reload.py`로 적용한다.

- 지금 상태를 먼저 읽고 다른 것만 바꾼다. 그래서 두 번째 실행은 `changed=0`이다(멱등성).
- `host_vars`에 없는 주소, 정적 경로, VLAN, FRR 설정은 지운다. 장비에서 직접 친 설정은
  다음 `make deploy` 때 사라지므로, 남기려면 `host_vars`에 적는다.
- 리눅스 모듈은 IPv4만 다룬다. 관리망 `eth0`의 주소는 건드리지 않지만,
  `eth0`으로 나가는 기본 경로는 지운다. 실습 패킷이 관리망으로 새지 않게 하기 위해서다.
- FRR은 커널의 도메인 이름을 `domainname` 줄로 스스로 붙인다(WSL에서는 `localdomain`).
  지워지지 않는 줄이라 설정 비교에서 뺀다.

## verify가 확인하는 것

| 대상 | 확인 |
|---|---|
| 스위치 | STP가 켜져 있는가, 루트 브리지(sw1), 막힌 포트, 포트별 VLAN |
| 라우터 | OSPF 이웃 FULL, BGP 세션 Established, AS-path prepend |
| PC | 모든 PC끼리 ping, traceroute로 본 평소 경로(양방향 r2-r3) |

틀린 것이 있으면 끝까지 확인한 뒤 마지막에 목록으로 보여 주고 실패한다. 예를 들어
r2의 local-preference를 지우면 다음처럼 나온다.

```
h1 경로: h4까지 기대 r1 > r2 > r3 > h4 / 실제 r1 > r3 > h4
```

## 값을 바꿀 때

주소와 이름의 기준은 [docs/design.md](../docs/design.md)다. 문서를 먼저 고치고 `host_vars`를 고친다.
평소 경로가 바뀌면 `group_vars/lab.yml`의 `verify_paths`도 고친다.
