# netauto-lab

Containerlab으로 가상 라우터·스위치 망을 만들고, VLAN·OSPF·BGP를 직접 구성한 뒤 같은 망을 Ansible로 자동 구성하고 검증하는 개인 실습 저장소예요. CCNA 공부 내용을 코드로 남기는 게 목표예요.

## 최종 목표

- 명령 세 개로 같은 망을 누구나 다시 띄울 수 있어요: `make lab` → `make deploy` → `make verify`
- 빈 장비에 Ansible을 한 번 실행하면 VLAN, OSPF, BGP까지 구성되고, 검증 플레이북이 모두 통과해요.
- 단계별로 무엇을 배웠고 어디서 막혔는지 `labs/*/NOTES.md`에 남아요.

## 진행 현황

| 주차 | 기간 | 주제 | 폴더 | 상태 |
|---|---|---|---|---|
| 0 | 12/24~12/29 | 설치, 2노드 랩 | [labs/00-two-node](labs/00-two-node) | ⬜ |
| 1 | 1/4~1/10 | 기본 토폴로지, 정적 라우팅 | [labs/01-basic](labs/01-basic) | ⬜ |
| 2 | 1/11~1/17 | VLAN, 트렁크, SVI, STP | [labs/02-vlan](labs/02-vlan) | ⬜ |
| 3 | 1/18~1/24 | OSPF 단일·다중 영역 | [labs/03-ospf](labs/03-ospf) | ⬜ |
| 4 | 1/25~1/31 | eBGP, iBGP, 경로 정책 | [labs/04-bgp](labs/04-bgp) | ⬜ |
| 5 | 2/1~2/7 | Ansible 기초, 설정 백업 | [ansible](ansible) | ⬜ |
| 6 | 2/8~2/14 | Ansible로 전체 망 구성 | [ansible](ansible) | ⬜ |
| 7 | 2/15~2/21 | 자동 검증, GitHub Actions CI | [tests](tests) | ⬜ |
| 8 | 2/22~2/28 | README·데모 마무리 | - | ⬜ |

주차별 목표와 체크포인트는 [docs/plan.md](docs/plan.md)에 있어요.

## 저장소 구성

```
netauto-lab/
├── README.md
├── Makefile              # make lab / make destroy (이후 deploy, verify 추가)
├── docs/
│   ├── plan.md           # 주차별 계획과 체크포인트
│   └── setup.md          # 윈도우(WSL2)·맥 설치 메모
├── topology/             # 최종 토폴로지와 구성도
├── labs/                 # 단계별 실습 (토폴로지, 손으로 친 설정, NOTES.md)
├── ansible/              # inventory, host_vars, templates, playbooks
└── tests/                # 배포 후 확인 항목
```

## 쓰는 도구

| 도구 | 용도 |
|---|---|
| [Containerlab](https://containerlab.dev/) | 가상 망 띄우기 (윈도우는 WSL2 위에서) |
| FRRouting (FRR) | 라우터. 오픈소스, Cisco와 비슷한 CLI |
| Arista cEOS | 스위치와 Ansible 자동화. arista.com 가입 후 직접 받아 import |
| Ansible | 설정 자동화와 검증 |

Arista cEOS 이미지는 라이선스 때문에 이 저장소에 넣지 않아요. 받는 방법은 [docs/setup.md](docs/setup.md)에 있어요.

## 시작하기 (0주차)

```bash
make lab       # labs/00-two-node 배포
make ping      # r1에서 r2로 ping
make destroy   # 랩 내리기
```
