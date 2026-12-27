# 4주차: eBGP, iBGP, 경로 정책

목표와 체크포인트는 [주차별 계획](../../docs/plan.md)에서 확인한다.

## 토폴로지

```text
h1·h2 ── sw1 ══ r1 ── r2 ── r3 ── h4
          ║║     └───────────┘
         sw2 ── h3
```

r1과 r2는 AS 65001, r3은 AS 65002에 있다. AS 65001은 VLAN 10과 20의
대역을, AS 65002는 h4가 있는 `10.200.0.0/24`를 광고한다.
AS 사이의 주 링크는 r2–r3이고 예비 링크는 r1–r3이다.

## 실행

저장소 루트에서 실행한다.

```bash
make lab LAB=04-bgp
bash labs/04-bgp/test.sh
sudo containerlab destroy -t labs/04-bgp/lab.clab.yml --cleanup
```

## 설정 핵심

- r1과 r2는 OSPF Area 0에서 루프백 주소를 주고받고, 그 주소로 iBGP를
  맺는다. `next-hop-self`를 써서 상대가 도달할 수 있는 루프백을 다음
  홉으로 알려 준다. r1은 VLAN 대역을 Area 1에 넣고 VLAN 인터페이스를
  passive로 설정해 호스트 쪽에서 이웃을 맺지 않는다. r2는 OSPF로 배운
  VLAN 대역을 BGP의 `network` 설정으로 r3에 광고한다.
- r2는 r3에서 받은 서버 대역에 local preference 200을 붙인다.
  r1은 AS 내부에서 이 값을 보고 h4로 갈 때 r2를 거친다.
- r1은 r3에 VLAN 대역을 광고할 때 AS 번호 65001을 두 번 덧붙인다.
  r3은 더 짧은 AS 경로를 광고한 r2를 거쳐 VLAN 쪽으로 돌아간다.

## 확인 방법

`test.sh`는 OSPF FULL, iBGP와 eBGP Established, BGP 경로 정책을
확인한다. h1·h2·h3에서 h4로 ping을 보내고 양쪽에서 traceroute를
실행해 정상, 장애, 복구 때 경로를 비교한다.

```bash
docker exec clab-bgp-r1 vtysh -c 'show bgp ipv4 unicast 10.200.0.0/24'
docker exec clab-bgp-r3 vtysh -c 'show bgp ipv4 unicast 10.10.10.0/24'
docker exec clab-bgp-h4 traceroute -n 10.10.10.11
```

## 확인 결과

WSL에서 새로 배포한 두 번 모두 OSPF 이웃이 FULL이었고, iBGP 한 세션과
eBGP 두 세션이 Established 상태였다. h1·h2·h3에서 h4로 ping이 통과했다.
정상일 때 두 방향 모두 r2–r3을 지났고, 이 링크를 내리자 두 방향 모두
r1–r3으로 우회했다. 링크를 다시 올리자 원래 경로로 돌아왔다.
두 시험 뒤 `destroy --cleanup`으로 랩을 내렸다.

시험용 복사본에서 r2의 local preference를 200에서 100으로 바꿔 다시
배포했다. 세 BGP 세션은 Established였고, `test.sh`는 정책 검사에서
실패를 출력하고 종료 코드 1을 반환했다. 시험 뒤 랩을 내리고 설정값을
200으로 되돌렸다.

## 배운 점

- iBGP는 같은 AS 안에서, eBGP는 서로 다른 AS 사이에서 경로를
  주고받는다. 이 랩의 iBGP는 OSPF가 알려 준 루프백 경로를 사용한다.
- local preference는 내 AS에서 나가는 길에 영향을 준다. AS 경로를
  길게 광고하면 상대 AS가 들어오는 길을 고를 때 영향을 줄 수 있다.

## 주의할 점

왕복 ping이 성공해도 두 방향의 경로가 다를 수 있다. 방식을 바꿔
시험할 때는 양쪽 호스트에서 각 홉을 확인한다. 링크 장애 시험은
r2의 eth2만 내리며 실패하거나 중단해도 포트를 다시 올린다.
