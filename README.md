<div align="center">

# 🌐 netauto-lab

### 네트워크 자동화 랩으로 도서관 와이파이가 느려지는 원인 찾기

[![CI](https://github.com/Jakpae/netauto-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Jakpae/netauto-lab/actions/workflows/ci.yml)
![프로젝트 시작](https://img.shields.io/badge/프로젝트_시작-2026.12.23-green?style=flat)
![현재 단계](https://img.shields.io/badge/현재_단계-도서관_측정_준비-yellow?style=flat)

[핵심 결과](#-핵심-결과) · [망 구성](#-망-구성) · [측정 방법](#-측정-방법) · [빠른 시작](#-빠른-시작) · [진행 현황](#-진행-현황)

<picture>
  <source media="(max-width: 600px)" srcset="docs/figures/overview-mobile.svg">
  <img src="docs/figures/overview.svg" width="100%" alt="프로젝트 개요: 도서관에서 게이트웨이 ping과 외부 ping을 나눠 재서 느린 구간을 찾고, Containerlab 랩에서 증상을 재현해 해결책을 시험한다">
</picture>

<sub>도서관 측정은 아직 시작하지 않았다. 그림의 학교망 구조는 단순하게 나타낸 것이며 실제 구성이 아니다.</sub>

</div>

## 📝 소개

시험 기간마다 느려지는 도서관 와이파이의 원인을 **구간별로 재서** 찾고, 해결책은 가상 네트워크에서 **먼저 시험**한다.

- **문제:** 도서관은 무선 간섭이 생기니 핫스팟을 켜지 말라고 안내한다. 하지만 와이파이가 느려서 핫스팟을 켜는 것일 수도 있다.
- **측정:** 같은 장비로 같은 자리에서 방학, 학기 중, 시험 기간을 재서 와이파이와 학교망 중 어디가 느린지 나눈다.
- **랩:** VLAN·OSPF·BGP로 된 가상 망을 Ansible로 자동 구성하고, 혼잡을 만들어 측정 방법과 해결책을 시험한다.

> **현재 단계: 도서관 측정 준비.** 측정 프로그램과 랩은 동작한다. 아래 결과는 모두 **가상 랩**에서 잰 값이며, 도서관의 원인을 뜻하지 않는다.

## 📊 핵심 결과

### 막힌 회선에 QoS를 적용하면

20 Mbit/s 회선을 일부러 막히게 하고, 병목 장비의 대기열을 FQ-CoDel로 바꿔 비교했다. 세 번 시행한 결과의 중앙값이다.

| 부하 | ping 중앙값 | ping p95 | 받는 속도 |
|---|---|---|---|
| UDP 1개 흐름 | 204 → **0.35 ms** | 204 → **0.57 ms** | 19.3 → 19.3 Mbit/s |
| TCP 16개 흐름 | 195 → **0.44 ms** | 204 → **1.10 ms** | 18.8 → 18.9 Mbit/s |

**속도는 그대로인데 지연만 줄었다.** ping이 느려진 이유는 병목 장비에 쌓인 대기열이었다.

<img src="labs/05-congestion/results/congestion-tcp.png" width="100%" alt="TCP 16개 흐름에서 QoS 적용 전후의 ping 분포와 처리량 그래프">

### 느린 구간을 맞히는가

| 일부러 만든 상황 | `probe` 판정 | 맞힌 횟수 |
|---|---|:---:|
| 와이파이 쪽 링크에 지연과 손실 | 와이파이 구간 | 3/3 |
| 외부 회선 혼잡 (UDP, TCP) | 학교망·외부 회선 | 6/6 |
| UDP 혼잡에 QoS 적용 | 정상 | 3/3 |
| TCP 혼잡에 QoS 적용 | 정상 | 3/3 |

원인을 알고 만든 상황에서 상태마다 표본 3개로 판정한 결과다. 실제 측정은 값이 더 흔들리므로 시기마다 20개 이상을 기본으로 한다. 조건과 전체 결과는 [05 랩 노트](labs/05-congestion/NOTES.md)에 있다.

## 🧭 망 구성

```mermaid
flowchart LR
    h1["h1<br/>VLAN 10"] --- sw1
    h2["h2<br/>VLAN 20"] --- sw1
    h3["h3<br/>VLAN 10"] --- sw2
    sw2 ---|"트렁크 2개<br/>(STP가 하나를 막음)"| sw1
    sw1 ---|"802.1Q<br/>트렁크"| r1
    subgraph as1["AS 65001"]
        r1 ---|"OSPF · iBGP"| r2
    end
    subgraph as2["AS 65002"]
        r3
    end
    r2 ---|"eBGP 주 경로"| r3
    r1 -.-|"eBGP 예비 경로"| r3
    r3 --- h4["h4<br/>외부 서버"]
```

- 라우터 3대는 FRR, 스위치 2대는 리눅스 브리지(VLAN, STP), PC 4대는 리눅스다. 모두 공개 이미지라 누구나 같은 망을 띄울 수 있다.
- `make deploy`는 장비마다 다른 부분만 고친다. 다시 실행하면 바뀌는 것이 없다.
- `make verify`는 설정이 정한 값과 같은지, OSPF·BGP 이웃과 ping, 지나가는 경로가 맞는지 확인하고 하나라도 틀리면 실패한다.

실제 학교망이 아니라 단순하게 만든 모형이다. 주소와 라우팅 정책은 [docs/design.md](docs/design.md)에 있다.

## 📡 측정 방법

공유기(게이트웨이)까지의 ping과 외부 서버까지의 ping을 **같은 시각에** 재서 느린 구간을 좁힌다.

| 게이트웨이 ping | 외부 ping | 의심할 곳 |
|---|---|---|
| 느림 | 느림 | 와이파이 구간 |
| 정상 | 느림 | 학교망 또는 외부 회선 |
| 정상 | 정상인데 체감은 느림 | DNS, 로그인 서버, 속도 제한 |

[`probe/`](probe/README.md)가 두 ping과 DNS, 로그인 상태, 신호 품질을 CSV로 남기고, **방학 데이터를 기준으로** 학기 중과 시험 기간을 판정한다. 읽을 수 있는 장비에서는 채널 사용률과 AP 접속 기기 수도 참고값으로 남긴다.

**한계**

- 랩은 유선 망이라 전파 간섭을 재현하지 못한다.
- 게이트웨이가 ping에 늦게 답하도록 설정돼 있으면 와이파이가 느린 것처럼 보일 수 있다. 가능하면 유선 측정과 비교한다.
- 웹페이지 로그인이 풀린 때의 측정값은 비교에서 뺀다.

## 🚀 빠른 시작

```bash
git clone https://github.com/Jakpae/netauto-lab
cd netauto-lab
```

### 와이파이 재기

맥이나 리눅스에서 Python 3.11 이상만 있으면 된다.

```bash
python3 probe/measure.py --period vacation --seat seat-a
```

### 랩 띄우기

Containerlab과 Docker가 설치된 리눅스가 필요하다. 윈도우는 Containerlab 전용 WSL 배포판을 쓴다. 설치 방법은 [docs/setup.md](docs/setup.md)에 있다.

```bash
make lab       # 라우터 2대짜리 가장 작은 랩
make ping      # 0% packet loss가 나오면 성공
```

### 최종 망을 자동으로 구성하기

Ansible도 필요하다([설치](docs/setup.md)).

```bash
make up        # 빈 장비 9대 띄우기
make deploy    # VLAN, OSPF, BGP 설정 넣기
make verify    # 설정과 동작 확인
make down      # 내리기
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
| `make test LAB=04-bgp` | 떠 있는 단계별 랩 확인 |
| `make up` / `make down` | 최종 망 띄우기 / 내리고 설정 삭제 |
| `make deploy` | 최종 망에 `host_vars`대로 설정 넣기. 다시 실행하면 다른 부분만 고친다 |
| `make verify` | 최종 망의 설정과 동작 확인. 하나라도 틀리면 실패 |
| `make backup` | 최종 망의 장비 설정을 `ansible/backups/`에 저장 |
| `make lint` | YAML과 Ansible 문법 검사 |

- 장비에서 친 설정은 `make save`를 해야 저장소에 남는다.
- 저장소의 `frr.conf`를 직접 고쳤다면 `make clean` 다음에 `make lab`을 해야 반영된다.

</details>

<details>
<summary><b>🧪 CI</b></summary>

[`.github/workflows/ci.yml`](.github/workflows/ci.yml)은 PR과 `main` 푸시마다 다음을 실행한다.

- YAML과 Ansible 문법 검사 (yamllint, ansible-lint)
- 2노드 랩 ping, 단계별 랩 01~04 배포와 시험
- 최종 망: 배포 → 다시 배포해 바뀌는 것이 없는지 확인 → 검증 → 일부러 고장 내 검증이 실패하는지 확인 → 복구 → 다시 검증
- `probe` 단위 테스트

05 랩(혼잡과 QoS)은 시간과 부하에 민감해 CI에서 돌리지 않는다.

</details>

## 📅 진행 현황

| 내용 | 폴더 | 상태 |
|---|---|:---:|
| 라우터 2대 연결 | [00-two-node](labs/00-two-node) | ✅ |
| 정적 라우팅 | [01-basic](labs/01-basic) | ✅ |
| VLAN, 트렁크, VLAN 간 라우팅, STP | [02-vlan](labs/02-vlan) | ✅ |
| OSPF 단일·다중 영역 | [03-ospf](labs/03-ospf) | ✅ |
| eBGP, iBGP, 경로 정책 | [04-bgp](labs/04-bgp) | ✅ |
| 혼잡 재현과 QoS | [05-congestion](labs/05-congestion) | ✅ |
| Ansible 자동 구성, 백업, 검증 | [ansible](ansible) | ✅ |
| 와이파이 측정 프로그램 | [probe](probe) | ✅ |
| 도서관 측정 (방학 → 학기 중 → 시험 기간) | - | ⬜ |
| 원인 분석과 해결책 정리 | - | ⬜ |

✅ 완료 · ⬜ 예정

## ⚙ 기술 스택

### 네트워크
<div>
<img src="https://img.shields.io/badge/Containerlab-1D5FA8?style=for-the-badge" alt="Containerlab">
<img src="https://img.shields.io/badge/FRRouting-C2570C?style=for-the-badge" alt="FRRouting">
<img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
<img src="https://img.shields.io/badge/WSL%202%20Debian-A81D33?style=for-the-badge&logo=debian&logoColor=white" alt="WSL 2 (Debian)">
</div>

### 자동화 · CI
<div>
<img src="https://img.shields.io/badge/Ansible-EE0000?style=for-the-badge&logo=ansible&logoColor=white" alt="Ansible">
<img src="https://img.shields.io/badge/GNU%20Make-A42E2B?style=for-the-badge&logo=gnu&logoColor=white" alt="GNU Make">
<img src="https://img.shields.io/badge/GitHub%20Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white" alt="GitHub Actions">
</div>

### 측정 · 분석
<div>
<img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/Matplotlib-11557C?style=for-the-badge" alt="Matplotlib">
<img src="https://img.shields.io/badge/iperf3-4B5563?style=for-the-badge" alt="iperf3">
</div>

## 🤔 기술적 이슈와 해결 과정

| 문제 | 해결 | 결과 |
|---|---|---|
| WSL이 꺼졌다 켜지면 랩 컨테이너가 멈춘 채 남아 **다시 배포할 수 없음** | `make lab`이 멈춘 랩을 먼저 정리하고 다시 배포 | 컨테이너를 멈춘 뒤 `make lab` 한 번으로 복구, ping 손실 0% |
| `make destroy`가 **장비에 저장한 설정까지 삭제** | 설정을 남기는 `destroy`와 전부 지우는 `clean`으로 나누고, 저장소로 옮기는 `save`를 추가 | 랩을 내렸다 올려도 저장한 설정이 남음 |
| 스위치로 쓰려던 Arista cEOS는 이미지를 **저장소와 CI에 넣을 수 없음** | FRR 이미지 안의 리눅스 브리지(VLAN 필터링, 커널 STP)로 대신함 | 최종 망의 라우터, 스위치, PC를 공개 이미지 하나로 구성 |
| OSPF 시간 설정이 어긋나도 이웃이 끊기기 전에는 정상으로 보여, `make verify`가 **고장을 놓침** | 동작 확인에 더해 장비 설정이 `host_vars`와 같은지도 비교 | 이웃이 끊기기 전에 잘못된 설정을 찾음 |
| 혼잡 랩에서 TCP에 QoS를 적용해도 **ping이 가끔 크게 튐** | Containerlab 기본 MTU 9500을 실제 이더넷처럼 1500으로 맞추고 다시 측정 | ping p95 7.7~14.0 → 1.0~1.2 ms, 판정 2/3 → 3/3 |


## 📁 폴더 구조

| 폴더 | 내용 | 문서 |
|---|---|---|
| `labs/` | 단계별 랩: 토폴로지, 설정, 시험, 배운 점 | 각 폴더의 `NOTES.md` |
| `probe/` | 와이파이 측정, 구간 판정, 그래프 | [README](probe/README.md) |
| `topology/` | 최종 망의 토폴로지 | [README](topology/README.md) |
| `ansible/` | 인벤토리, 장비별 변수, 템플릿, 플레이북 | [README](ansible/README.md) |
| `tests/` | 배포 후 확인 항목과 CI 설명 | [README](tests/README.md) |
| `docs/` | 최종 망 설계, 설치 메모, 그림(`figures/`) | [design.md](docs/design.md), [setup.md](docs/setup.md) |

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
