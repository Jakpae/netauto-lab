<div align="center">

# 🌐 netauto-lab

### 네트워크 자동화 랩으로 도서관 와이파이가 느려지는 원인 찾기

[![CI](https://github.com/Jakpae/netauto-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Jakpae/netauto-lab/actions/workflows/ci.yml)
![프로젝트 시작](https://img.shields.io/badge/프로젝트_시작-2026.12.23-green?style=flat)
![현재 단계](https://img.shields.io/badge/현재_단계-Ansible_자동_구성-yellow?style=flat)

[빠른 시작](#-빠른-시작) · [측정 방법](#-측정-방법) · [랩 결과](#-랩-결과) · [진행 현황](#-진행-현황) · [주차별 계획](docs/plan.md)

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
- **랩:** Containerlab으로 가상 망을 만들어 VLAN·OSPF·BGP를 구성하고, 같은 망을 Ansible로 자동 구성하고 검증한다.
- **공부:** CCNA에서 배우는 내용을 설정 파일과 기록으로 남긴다.

> **현재 단계: Ansible 자동 구성.** 단계별 랩 01~05와 측정 프로그램 `probe`가 동작한다. 도서관 측정은 시작하지 않았고, 아래 결과는 모두 가상 랩에서 잰 값이다.

**최종 목표**

- `make up` → `make deploy` → `make verify` 세 명령으로 같은 망을 누구나 다시 띄운다. (진행 중)
- 빈 장비에 Ansible을 한 번 실행하면 VLAN, OSPF, BGP가 구성되고 검증이 모두 통과한다.
- 도서관 와이파이가 어느 구간에서 느려지는지 데이터로 설명한다.

## 📊 측정 방법

같은 시각에 ping을 구간별로 나눠 재서 느린 곳을 좁힌다.

| 게이트웨이 ping | 외부 ping | 의심할 곳 |
|---|---|---|
| 느림 | 느림 | 와이파이 구간 |
| 정상 | 느림 | 학교망 또는 외부 회선 |
| 정상 | 정상인데 체감은 느림 | DNS, 로그인 서버, 속도 제한 |

[`probe/`](probe/README.md)의 `measure.py`가 두 ping과 DNS, 로그인 상태, 와이파이 정보를 CSV로 남기고, `diagnose.py`가 방학 데이터를 기준으로 느린 구간을 판정한다. 가능한 장비에서는 채널 사용률, AP 접속 기기 수, SNR도 참고값으로 기록한다.

| 시기 | 할 일 |
|---|---|
| 방학 (개강 전까지) | 맥북으로 시험 측정, 설치 허락 받기, 사람이 적을 때의 기준 데이터 모으기 |
| 학기 중 | 같은 장비로 같은 자리에서 계속 측정 |
| 시험 기간 | 같은 조건으로 측정하고 앞의 두 시기와 비교 |

**한계**

- Containerlab은 유선 망이라 전파 간섭을 재현하지 못한다. 랩에서는 혼잡, 지연, 손실을 일부러 만들어 측정 방법과 QoS 같은 해결책을 시험한다.
- 게이트웨이가 ping에 늦게 답하도록 설정돼 있으면 와이파이가 느린 것처럼 보일 수 있다. 가능하면 유선 측정과 비교한다.
- 학교 와이파이는 웹페이지로 로그인한다. 로그인이 풀린 때의 측정값은 따로 표시하고 비교에서 뺀다.

## 📈 랩 결과

[05 랩](labs/05-congestion/NOTES.md)에서 20 Mbit/s 회선을 일부러 막히게 하고, 병목 장비의 대기열을 FQ-CoDel(QoS)로 바꿔 비교했다. 값은 세 번 시행한 결과의 중앙값이다.

| 부하 | ping 중앙값 | ping p95 | 받는 속도 |
|---|---|---|---|
| UDP 1개 흐름 | 204 → **0.35 ms** | 204 → **0.56 ms** | 19.3 → 19.3 Mbit/s |
| TCP 16개 흐름 | 196 → **3.5 ms** | 201 → **13.3 ms** | 19.5 → 19.5 Mbit/s |

- **속도는 그대로인데 지연만 줄었다.** 막힌 회선에서 ping이 느려진 이유는 장비 안에 쌓인 대기열이었다.
- **`probe`는 일부러 느리게 만든 구간을 세 번 모두 맞혔다.** 접근 링크에 지연과 손실을 주면 와이파이 구간, 외부 회선을 막으면 학교망·외부 회선으로 판정했다.
- **표본이 적으면 판정이 흔들린다.** TCP에 QoS를 적용한 뒤에는 세 번 중 두 번만 정상으로 판정했다. 표본 3개 중 1개가 튀었기 때문이다. 실제 측정에서는 시기마다 20개 이상을 기본으로 한다.

<img src="labs/05-congestion/results/congestion-tcp.png" width="100%" alt="TCP 16개 흐름에서 QoS 적용 전후의 ping 분포와 처리량 그래프">

유선 가상 링크에서 잰 값이다. 실제 무선 간섭은 재현하지 못하며, 도서관의 원인을 뜻하지 않는다.

## 📅 진행 현황

| 주차 | 계획 기간 | 주제 | 폴더 | 상태 |
|:---:|---|---|---|:---:|
| 0 | 12/24~12/29 | 설치, 2노드 랩 | [labs/00-two-node](labs/00-two-node) | ✅ |
| 1 | 1/4~1/10 | 기본 토폴로지, 정적 라우팅 | [labs/01-basic](labs/01-basic) | ✅ |
| 2 | 1/11~1/17 | VLAN, 트렁크, VLAN 간 라우팅, STP | [labs/02-vlan](labs/02-vlan) | ✅ |
| 3 | 1/18~1/24 | OSPF 단일·다중 영역 | [labs/03-ospf](labs/03-ospf) | ✅ |
| 4 | 1/25~1/31 | eBGP, iBGP, 경로 정책 | [labs/04-bgp](labs/04-bgp) | ✅ |
| 5 | 2/1~2/7 | Ansible 기초, 설정 백업 | [ansible](ansible) | 🔄 |
| 6 | 2/8~2/14 | Ansible로 전체 망 구성 | [ansible](ansible) | 🔄 |
| 7 | 2/15~2/21 | 자동 검증, CI 확장 | [tests](tests) | 🔄 |
| 8 | 2/22~2/28 | README·데모 마무리 | - | ⬜ |
| 추가 | - | 혼잡 재현과 QoS | [labs/05-congestion](labs/05-congestion) | ✅ |
| 추가 | - | 와이파이 측정 프로그램 | [probe](probe) | ✅ |
| 추가 | 방학~시험 기간 | 도서관 측정 | - | ⬜ |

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

### 측정 · 분석
<div>
<img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/Matplotlib-11557C?style=for-the-badge" alt="Matplotlib">
<img src="https://img.shields.io/badge/iperf3-4B5563?style=for-the-badge" alt="iperf3">
</div>

### 적용 중 · 예정
<div>
<img src="https://img.shields.io/badge/Ansible-EE0000?style=for-the-badge&logo=ansible&logoColor=white" alt="Ansible">
<img src="https://img.shields.io/badge/Raspberry%20Pi-A22846?style=for-the-badge&logo=raspberrypi&logoColor=white" alt="Raspberry Pi">
</div>

## 🤔 기술적 이슈와 해결 과정

| 문제 | 해결 | 결과 |
|---|---|---|
| WSL이 꺼졌다 켜지면 랩 컨테이너가 멈춘 채 남아 **다시 배포할 수 없음** | `make lab`이 멈춘 랩을 먼저 정리하고 다시 배포 | 컨테이너를 멈춘 뒤 `make lab` 한 번으로 복구, ping 손실 0% |
| `make destroy`가 **장비에 저장한 설정까지 삭제** | 설정을 남기는 `destroy`와 전부 지우는 `clean`으로 나누고, 저장소로 옮기는 `save`를 추가 | 랩을 내렸다 올려도 저장한 설정이 남음 |
| 스위치로 쓰려던 Arista cEOS는 이미지를 **저장소와 CI에 넣을 수 없음** | FRR 이미지 안의 리눅스 브리지(VLAN 필터링, 커널 STP)로 대신함 | 최종 망의 라우터, 스위치, PC를 공개 이미지 하나로 구성 |

실습하면서 배운 점과 막힌 곳은 `labs/*/NOTES.md`에 적는다.

## 🚀 빠른 시작

Containerlab과 Docker가 설치된 리눅스에서 실행한다. 윈도우는 Containerlab 전용 WSL 배포판을 쓴다. 설치 방법은 [docs/setup.md](docs/setup.md)에 있다.

```bash
git clone https://github.com/Jakpae/netauto-lab
cd netauto-lab
make lab       # 2노드 랩 배포 (PC를 껐다 켠 뒤에도 이걸로)
make ping      # r1에서 r2로 ping
```

`0% packet loss`가 나오면 성공이다. 단계별 랩은 폴더 이름을 넣어 띄우고 `test.sh`로 확인한다.

```bash
make lab LAB=04-bgp
bash labs/04-bgp/test.sh
make clean LAB=04-bgp
```

와이파이 측정은 랩 없이 맥이나 리눅스에서 Python 3.11 이상으로 실행한다. 사용법은 [probe/README.md](probe/README.md)에 있다.

```bash
python3 probe/measure.py --period vacation --seat seat-a
```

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

단계별 랩 01~05와 `probe` 단위 테스트는 아직 CI에서 돌리지 않는다. Ansible 검증과 함께 추가한다.

</details>

## 📁 폴더 구조

| 폴더 | 내용 | 문서 |
|---|---|---|
| `labs/` | 단계별 실습: 토폴로지, 설정, 배운 점 | 각 폴더의 `NOTES.md` |
| `probe/` | 와이파이 측정, 구간 판정, 그래프 | [README](probe/README.md) |
| `topology/` | 최종 망의 토폴로지 (진행 중) | [README](topology/README.md) |
| `ansible/` | 인벤토리, 장비별 변수, 템플릿, 플레이북 (진행 중) | [README](ansible/README.md) |
| `tests/` | 배포 후 확인 항목 (진행 중) | [README](tests/README.md) |
| `docs/` | 최종 망 설계, 계획, 설치 메모, 그림(`figures/`) | [design.md](docs/design.md), [plan.md](docs/plan.md), [setup.md](docs/setup.md) |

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
