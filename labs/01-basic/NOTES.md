# 1주차: 기본 토폴로지와 정적 라우팅

목표와 체크포인트는 [주차별 계획](../../docs/plan.md)에서 확인한다.

## 토폴로지

```text
h1 ── r1 ── r2 ── r3 ── h4
       └───────────┘
```

스위치가 들어가기 전 단계라 h1을 r1의 eth3에 직접 연결한다. h1은
`10.10.10.11/24`, h4는 `10.200.0.14/24`를 쓴다. 라우터 사이 세 링크에는
[주소 설계](../../docs/design.md)의 /30 대역을 쓴다.

## 실행

저장소 루트에서 실행한다.

```bash
make lab LAB=01-basic
bash labs/01-basic/test.sh
sudo containerlab destroy -t labs/01-basic/lab.clab.yml --cleanup
```

## 설정 핵심

- 호스트의 기본 경로는 eth1에 있는 게이트웨이를 향한다. h1은 r1의
  `10.10.10.1`, h4는 r3의 `10.200.0.1`을 쓴다.
- FRR의 `ip route`로 목적지 대역과 다음 라우터 주소를 지정한다.
  r1과 r3은 상대편 호스트 대역을 r2로 보내고, r2는 두 호스트 대역을 각각
  r1과 r3으로 보낸다.

## 확인 방법

`test.sh`는 양방향으로 ping을 실행하고 traceroute의 각 홉 주소를 비교한다.
r1에서 경로표와 h1에서 실제 경로를 따로 확인할 수 있다.

```bash
docker exec clab-basic-r1 vtysh -c 'show ip route static'
docker exec clab-basic-h1 traceroute -n 10.200.0.14
```

## 확인 결과

WSL에서 처음부터 두 번 배포해 양방향 ping과 traceroute가 모두 통과했다.
h1에서 h4로 갈 때는 r1 → r2 → r3, 반대 방향에서는 r3 → r2 → r1을
지났다. `make lab LAB=01-basic`으로도 한 번 더 배포해 같은 검사를
통과했다. 각 시험 뒤 `destroy --cleanup`으로 랩을 내렸다.

## 배운 점

- 직접 연결된 대역의 경로는 인터페이스 주소를 설정하면 생긴다. 정적 경로는
  그 너머의 대역에 도달할 때 쓸 다음 홉을 지정한다.
- ping은 요청과 응답이 모두 도달해야 성공한다. traceroute는 TTL을 홉마다
  하나씩 늘려 어느 라우터를 지나는지 보여 준다.

## 주의할 점

r1–r3 직통 링크를 연결해 두고 아직 정적 예비 경로를 넣지 않는다.
이 단계에서는 r2를 지나는 경로를 직접 지정한다.
