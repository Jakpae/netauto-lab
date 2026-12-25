<div align="center">

# 🌐 netauto-lab

### 네트워크 자동화 랩으로 도서관 와이파이가 느려지는 원인 찾기

[![CI](https://github.com/Jakpae/netauto-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Jakpae/netauto-lab/actions/workflows/ci.yml)
![프로젝트 시작](https://img.shields.io/badge/프로젝트_시작-2026.12.23-green?style=flat)
![현재 단계](https://img.shields.io/badge/현재_단계-0주차_2노드_랩-yellow?style=flat)

[빠른 시작](#-빠른-시작) · [측정 방법](#-측정-방법) · [진행 현황](#-진행-현황) · [주차별 계획](docs/plan.md)

<picture>
  <source media="(max-width: 600px)" srcset="docs/figures/overview-mobile.svg">
  <img src="docs/figures/overview.svg" width="100%" alt="프로젝트 개요: 도서관에서 게이트웨이 ping과 외부 ping을 나눠 재서 느린 구간을 찾고, Containerlab 랩에서 증상을 재현해 해결책을 시험한다">
</picture>

<sub>도서관 측정은 아직 계획 단계다. 학교망 구조는 단순하게 나타낸 것이며 실제 구성이 아니다.</sub>

</div>

## 📝 소개

시험 기간마다 느려지는 도서관 와이파이의 원인을 **구간별로 재서** 찾고, 랩에서 재현할 수 있는 해결책은 **먼저 시험**한다.

- **문제:** 무선 간섭이 생기니 핫스팟을 켜지 말라고 안내한다. 하지만 와이파이가 느려서 핫스팟을 켜는 것일 수도 있다.
- **방법:** 같은 장비로 같은 자리에서 방학, 학기 중, 시험 기간의 속도와 ping을 재서 비교한다.
- **랩:** Containerlab으로 가상 망을 만들어 VLAN·OSPF·BGP를 직접 구성하고, 같은 망을 Ansible로 자동 구성하고 검증한다.
- **공부:** CCNA에서 배우는 내용을 설정 파일과 기록으로 남긴다.

> **현재 단계: 0주차, 2노드 랩.** 도서관 측정은 시작하지 않았고, 아직 측정 결과가 없다.

**최종 목표**

- `make lab` → `make deploy` → `make verify` 세 명령으로 같은 망을 누구나 다시 띄운다. (`deploy`, `verify`는 5~7주차에 추가)
- 빈 장비에 Ansible을 한 번 실행하면 VLAN, OSPF, BGP가 구성되고 검증이 모두 통과한다.
- 도서관 와이파이가 어느 구간에서 느려지는지 데이터로 설명한다.

## 📊 측정 방법

같은 시각에 ping을 구간별로 나눠 재서 느린 곳을 좁힌다.

| 게이트웨이 ping | 외부 ping | 의심할 곳 |
|---|---|---|
| 느림 | 느림 | 와이파이 구간 |
| 정상 | 느림 | 학교망 또는 외부 회선 |
| 정상 | 정상인데 체감은 느림 | DNS, 로그인 서버, 속도 제한 |

| 시기 | 할 일 |
|---|---|
| 방학 (개강 전까지) | 맥북으로 시험 측정, 설치 허락 받기, 사람이 적을 때의 기준 데이터 모으기 |
| 학기 중 | 같은 장비로 같은 자리에서 계속 측정 |
| 시험 기간 | 같은 조건으로 측정하고 앞의 두 시기와 비교 |

**한계**

- Containerlab은 유선 망이라 전파 간섭을 재현하지 못한다. 랩에서는 혼잡, 지연, 손실을 일부러 만들어 측정 방법과 QoS 같은 해결책을 시험한다.
- 게이트웨이가 ping에 늦게 답하도록 설정돼 있으면 와이파이가 느린 것처럼 보일 수 있다. 가능하면 유선 측정과 비교한다.
- 학교 와이파이는 웹페이지로 로그인한다. 로그인이 풀린 때의 측정값은 따로 표시하고 비교에서 뺀다.

## 📅 진행 현황

| 주차 | 기간 | 주제 | 폴더 | 상태 |
|:---:|---|---|---|:---:|
| 0 | 12/24~12/29 | 설치, 2노드 랩 | [labs/00-two-node](labs/00-two-node) | ✅ |
| 1 | 1/4~1/10 | 기본 토폴로지, 정적 라우팅 | [labs/01-basic](labs/01-basic) | ⬜ |
| 2 | 1/11~1/17 | VLAN, 트렁크, SVI, STP | [labs/02-vlan](labs/02-vlan) | ⬜ |
| 3 | 1/18~1/24 | OSPF 단일·다중 영역 | [labs/03-ospf](labs/03-ospf) | ⬜ |
| 4 | 1/25~1/31 | eBGP, iBGP, 경로 정책 | [labs/04-bgp](labs/04-bgp) | ⬜ |
| 5 | 2/1~2/7 | Ansible 기초, 설정 백업 | [ansible](ansible) | ⬜ |
| 6 | 2/8~2/14 | Ansible로 전체 망 구성 | [ansible](ansible) | ⬜ |
| 7 | 2/15~2/21 | 자동 검증, CI 확장 | [tests](tests) | ⬜ |
| 8 | 2/22~2/28 | README·데모 마무리 | - | ⬜ |

✅ 완료 · 🔄 진행 중 · ⬜ 예정. 주차별 목표와 체크포인트는 [docs/plan.md](docs/plan.md)에 있다.

## ⚙ 기술 스택

### 네트워크 랩
<div>
<img src="https://img.shields.io/badge/Containerlab-1D5FA8?style=for-the-badge" alt="Containerlab">
<img src="https://img.shields.io/badge/FRRouting-C2570C?style=for-the-badge" alt="FRRouting">
<img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
<img src="https://img.shields.io/badge/WSL%202%20Debian-A81D33?style=for-the-badge&logo=debian&logoColor=white" alt="WSL 2 (Debian)">
</div>

### 자동화 · CI
<div>
<img src="https://img.shields.io/badge/GNU%20Make-A42E2B?style=for-the-badge&logo=gnu&logoColor=white" alt="GNU Make">
<img src="https://img.shields.io/badge/GitHub%20Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white" alt="GitHub Actions">
</div>

### 사용 예정
<div>
<img src="https://img.shields.io/badge/Arista%20cEOS-2B4A6F?style=for-the-badge" alt="Arista cEOS">
<img src="https://img.shields.io/badge/Ansible-EE0000?style=for-the-badge&logo=ansible&logoColor=white" alt="Ansible">
<img src="https://img.shields.io/badge/Raspberry%20Pi-A22846?style=for-the-badge&logo=raspberrypi&logoColor=white" alt="Raspberry Pi">
</div>

## 🤔 기술적 이슈와 해결 과정

| 문제 | 해결 | 결과 |
|---|---|---|
| WSL이 꺼졌다 켜지면 랩 컨테이너가 멈춘 채 남아 **다시 배포할 수 없음** | `make lab`이 멈춘 랩을 먼저 정리하고 다시 배포 | 컨테이너를 멈춘 뒤 `make lab` 한 번으로 복구, ping 손실 0% |
| `make destroy`가 **장비에서 직접 친 설정까지 삭제** | 설정을 남기는 `destroy`와 전부 지우는 `clean`으로 나누고, 저장소로 옮기는 `save`를 추가 | 랩을 내렸다 올려도 저장한 설정이 남음 |

실습하면서 배운 점과 막힌 곳은 `labs/*/NOTES.md`에 적는다.

## 🚀 빠른 시작

Containerlab과 Docker가 설치된 리눅스에서 실행한다. 윈도우는 Containerlab 전용 WSL 배포판을 쓴다. 설치 방법은 [docs/setup.md](docs/setup.md)에 있다.

```bash
git clone https://github.com/Jakpae/netauto-lab
cd netauto-lab
make lab       # 2노드 랩 배포 (PC를 껐다 켠 뒤에도 이걸로)
make ping      # r1에서 r2로 ping
```

`0% packet loss`가 나오면 성공이다.

<details>
<summary><b>🧰 전체 명령</b></summary>

| 명령 | 내용 |
|---|---|
| `make help` | 명령 목록 |
| `make lab` | 랩 띄우기. 다른 랩은 `make lab LAB=01-basic`처럼 폴더 이름을 넣는다 |
| `make status` | 랩 상태 보기 |
| `make cli N=r1` | FRR 라우터 접속 |
| `make ping FROM=r1 TO=10.0.12.2` | ping 확인 |
| `make save` | FRR 장비 설정을 `labs/<랩>/<노드>/frr.conf`로 저장 |
| `make destroy` | 랩 내리기. 장비에 저장한 설정은 남는다 |
| `make clean` | 랩을 내리고 장비에 저장한 설정까지 삭제 |

- 장비에서 친 설정은 `make save`를 해야 저장소에 남는다.
- 저장소의 `frr.conf`를 직접 고쳤다면 `make clean` 다음에 `make lab`을 해야 반영된다.

</details>

<details>
<summary><b>🧪 CI</b></summary>

[`.github/workflows/ci.yml`](.github/workflows/ci.yml)은 PR과 `main` 푸시마다 다음을 실행한다.

- YAML 문법 검사 (yamllint)
- 2노드 랩을 실제로 배포하고 ping 확인

Arista cEOS 이미지는 라이선스 때문에 저장소에 넣지 않으므로, CI에서는 공개 이미지인 FRR만 쓴다.

</details>

## 📁 폴더 구조

| 폴더 | 내용 | 문서 |
|---|---|---|
| `labs/` | 단계별 실습: 토폴로지, 직접 친 설정, 배운 점 | 각 폴더의 `NOTES.md` |
| `topology/` | 최종 토폴로지와 구성도 (예정) | [README](topology/README.md) |
| `ansible/` | 인벤토리, 장비별 변수, 템플릿, 플레이북 (예정) | [README](ansible/README.md) |
| `tests/` | 배포 후 확인 항목 (예정) | [README](tests/README.md) |
| `docs/` | 계획, 설치 메모, 그림(`figures/`) | [plan.md](docs/plan.md), [setup.md](docs/setup.md) |

## ⚠️ 측정 원칙

- 도서관 장비 설치와 상시 측정은 도서관·전산 부서의 **허락을 받은 뒤** 시작한다.
- 다른 사람의 통신 내용은 수집하지 않는다. 주변 핫스팟은 이름 없이 개수만 기록한다.
- 속도 측정은 망에 부담을 주므로 가끔만 하고, 평소에는 ping 위주로 잰다.
- 고장과 혼잡 실험은 랩 안에서만 한다.

## 💁 만든 사람

| 개발 |
|:---:|
| <img src="https://github.com/Jakpae.png?size=120" width="120" alt="Jakpae"/> |
| [Jakpae](https://github.com/Jakpae) |

IP 계획, VLAN·OSPF·BGP 설정, 고장 원인 찾기, 첫 Ansible 플레이북은 직접 한다. Makefile, CI, README, 그림은 AI 에이전트(Claude)의 도움을 받아 만들었다.
