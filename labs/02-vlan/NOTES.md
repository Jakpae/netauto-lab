# 2주차: VLAN, 트렁크, SVI, STP

목표와 체크포인트는 [주차별 계획](../../docs/plan.md)에서 확인한다.

## 토폴로지

```text
h1 (VLAN 10) ─┐
              sw1 ══ r1
h2 (VLAN 20) ─┘║║
              sw2 ── h3 (VLAN 10)
```

r1–sw1 트렁크와 sw1–sw2의 두 트렁크가 VLAN 10과 20을 전달한다.
VLAN 10의 게이트웨이는 r1의 `10.10.10.1`, VLAN 20의 게이트웨이는
`10.10.20.1`이다.

## 실행

저장소 루트에서 실행한다. 태그를 검사하려면 리눅스 호스트에
`tcpdump`가 있어야 하며 패킷 캡처에 `sudo` 권한을 쓸 수 있어야 한다.

```bash
make lab LAB=02-vlan
bash labs/02-vlan/test.sh
sudo containerlab destroy -t labs/02-vlan/lab.clab.yml --cleanup
```

## 설정 핵심

- 두 스위치는 리눅스 브리지 `br0`에서 VLAN 필터링과 커널 STP를 켠다.
  액세스 포트는 들어오는 태그 없는 프레임에 PVID를 적용하며, 트렁크는
  VLAN 10과 20을 태그와 함께 전달한다.
- r1의 `eth3.10`, `eth3.20`이 각 VLAN의 게이트웨이다. r1은
  한 VLAN에서 받은 IP 패킷을 다른 VLAN으로 전달한다.
- sw1은 우선순위 값이 가장 작아 루트 브리지가 된다. sw2는 비용이
  낮은 eth1을 사용하고 평소에는 eth2를 차단한다.

## 확인 방법

`test.sh`는 h1–h3이 같은 VLAN에서 직접 통신하고 h1–h2가 r1을 거치는지
확인한다. sw1에서 r1 쪽 트렁크를 캡처해 802.1Q 태그를 읽는다. sw2에서
차단된 링크와 주 링크를 하나씩 내려 통신을 확인하고 포트를 다시 올린다.

```bash
docker exec clab-vlan-sw1 bridge vlan show
docker exec clab-vlan-sw2 bridge link
docker exec clab-vlan-h1 traceroute -n 10.10.20.12
```

## 확인 결과

WSL에서 새로 배포한 두 번 모두 h1–h3은 직접 통신했고, h1–h2는 r1을
거쳤다. 두 시험에서 sw1–r1 트렁크의 ICMP 요청에 `802.1Q (0x8100)`
태그가 붙었다. 같은 요청이 r1으로 들어갈 때는 `vlan 10`, r1에서
다시 나올 때는 `vlan 20`이었다.

sw2의 eth2는 평소 차단 상태였다. eth2만 내려도 통신이 유지됐고,
주 링크인 eth1을 내리자 eth2가 전달 상태로 바뀌어 h1–h3 ping이
다시 성공했다. eth1을 올린 뒤 원래 STP 상태와 ping을 확인하고
`destroy --cleanup`으로 랩을 내렸다.

## 배운 점

- VLAN은 스위치를 공유하는 장치의 브로드캐스트 범위를 나눈다.
  다른 VLAN으로 보내려면 라우터의 게이트웨이를 거친다.
- STP는 고리가 생기지 않도록 중복 경로를 막아 둔다. 주 링크에 장애가
  나면 막아 둔 경로를 전달 상태로 바꾼다.

## 주의할 점

이 랩은 STP 상태 변화를 짧게 관찰하려고 브리지 타이머와 MAC 주소
보관 시간을 줄인다. 포트를 다시 올린 뒤에도 STP가 수렴할 시간이 필요하다.
