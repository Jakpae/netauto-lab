# netauto-lab

Containerlab으로 가상 라우터·스위치 망을 만들고, VLAN·OSPF·BGP를 직접 구성한 뒤 같은 망을 Ansible로 자동 구성하고 검증하는 개인 실습 저장소예요. CCNA 공부 내용을 코드로 남기고, 이 랩을 이용해 **학교 도서관 와이파이가 왜 느려지는지** 데이터로 알아보는 게 목표예요.

## 왜 만드나요

시험 기간이 되면 도서관 와이파이가 많이 느려져요. 무선 간섭이 생기니 핫스팟을 켜지 말라는 안내가 나오지만, 와이파이가 느려서 핫스팟을 켜는 것일 수도 있어요. 그래서 원인이 와이파이 구간인지 학교망인지 직접 재서 가려 보려고 해요.

## 최종 목표

- 명령 세 개로 같은 망을 누구나 다시 띄울 수 있어요: `make lab` → `make deploy` → `make verify`
- 빈 장비에 Ansible을 한 번 실행하면 VLAN, OSPF, BGP까지 구성되고, 검증 플레이북이 모두 통과해요.
- 단계별로 무엇을 배웠고 어디서 막혔는지 `labs/*/NOTES.md`에 남아요.
- 도서관 같은 자리에서 방학, 학기 중, 시험 기간의 속도와 ping을 재서 비교하고, 느려지는 구간을 데이터로 설명해요.
- 해결책 중 랩에서 재현할 수 있는 것은 랩에서 먼저 검증해요.

## 도서관 와이파이 측정 (계획)

| 시기 | 할 일 |
|---|---|
| 방학 (개강 전까지) | 맥북으로 시험 측정, 설치 허락 받기, 사람이 적을 때의 기준 데이터 모으기 |
| 학기 중 | 같은 장비로 같은 자리에서 계속 측정 |
| 시험 기간 | 같은 조건으로 측정하고 앞의 두 시기와 비교 |

상시 측정은 라즈베리 파이로 할 예정이에요. 같은 시각에 구간을 나눠 ping을 재서 느린 곳을 좁혀요.

| 게이트웨이 ping | 외부 ping | 의심할 곳 |
|---|---|---|
| 느림 | 느림 | 와이파이 구간 |
| 정상 | 느림 | 학교망 또는 외부 회선 |
| 정상 | 정상인데 체감은 느림 | DNS, 로그인 서버, 속도 제한 |

- 학교 와이파이는 웹페이지로 로그인해요. 로그인이 풀린 때의 측정값은 따로 표시하고 비교에서 빼요.
- 장비 설치와 상시 측정은 도서관·전산 부서의 허락을 받은 뒤에 시작해요.
- 다른 사람의 통신 내용은 수집하지 않고, 주변 핫스팟은 이름 없이 개수만 기록해요.
- Containerlab은 유선 망이라 전파 간섭은 재현하지 못해요. 랩에서는 회선 혼잡, 지연, 손실을 일부러 만들어 측정 방법과 QoS 같은 해결책을 시험해요.

## 랩 진행 현황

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
| 라즈베리 파이 (예정) | 도서관 와이파이 상시 측정 |

Arista cEOS 이미지는 라이선스 때문에 이 저장소에 넣지 않아요. 받는 방법은 [docs/setup.md](docs/setup.md)에 있어요.

## 시작하기 (0주차)

```bash
make lab       # labs/00-two-node 배포
make ping      # r1에서 r2로 ping
make destroy   # 랩 내리기
```
