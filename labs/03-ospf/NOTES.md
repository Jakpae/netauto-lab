# 3주차: OSPF 단일·다중 영역

목표와 체크포인트는 [주차별 계획](../../docs/plan.md)에서 확인한다.

## 토폴로지

```text
      Area 0     Area 0
  r1 ─────── r2 ─────── r3
   └────────────────────┘
           Area 1
```

r1과 r2의 루프백은 Area 0, r3의 루프백은 Area 1에 속한다.
각 라우터의 루프백 주소는 `1.1.1.1/32`, `2.2.2.2/32`, `3.3.3.3/32`다.

## 실행

저장소 루트에서 실행한다.

```bash
make lab LAB=03-ospf
bash labs/03-ospf/test.sh
sudo containerlab destroy -t labs/03-ospf/lab.clab.yml --cleanup
```

## 설정 핵심

- 라우터 세 대가 모두 OSPF에 참여한다. r1과 r3은 Area 0과
  Area 1에 붙어 있는 영역 경계 라우터(ABR)다.
- 라우터 사이에는 `ip ospf network point-to-point`를 설정한다.
  양 끝에 라우터 한 대씩만 있으므로 DR과 BDR을 선출하지 않는다.
- r1은 평소 Area 1의 직통 링크로 r3에 도달한다. 직통 링크가 내려가면
  Area 0에서 r2를 거쳐 r3에 도달한다.

## 확인 방법

`test.sh`는 각 링크의 양 끝에서 OSPF 이웃이 FULL인지 확인한다.
r2에서 r3의 루프백이 영역 간 경로인지 확인하고, r1의 eth2를 내린 뒤
다음 홉 변경과 ping 성공까지 걸린 시간을 잰다. 포트를 다시 올리고
직통 경로가 돌아오는지도 확인한다.

```bash
docker exec clab-ospf-r1 vtysh -c 'show ip ospf neighbor'
docker exec clab-ospf-r2 vtysh -c 'show ip ospf route'
docker exec clab-ospf-r1 ip route get 3.3.3.3
```

## 확인 결과

WSL에서 새로 배포한 두 번 모두 세 링크의 양쪽 이웃이 FULL이었다.
r2에서 `3.3.3.3/32`가 영역 간 경로(`N IA`)로 표시됐다. 직통 링크를
내리는 명령부터 r2를 통한 우회와 ping 응답 확인까지 첫 시험은
445 ms, 둘째 시험은 423 ms가 걸렸다. 두 번 모두 링크를 다시 올리자
직통 경로가 돌아왔고, 시험을 마친 뒤 `destroy --cleanup`으로 랩을 내렸다.

## 배운 점

- FULL은 두 이웃이 해당 영역의 링크 상태 정보를 모두 맞춘 상태다.
- OSPF는 같은 영역의 경로를 영역 간 경로보다 먼저 선택한다. r1–r3
  직통 링크가 내려가면 경로표의 다음 홉이 r2로 바뀐다.

## 주의할 점

측정값에는 링크를 내리는 명령 실행 시간, 재확인 간격, ping 시간이
포함된다. `test.sh`는 도중에 실패해도 내린 포트를 다시 올린다.
