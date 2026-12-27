# 도서관 와이파이 측정 프로그램 (`probe`)

같은 장비로 같은 자리에서 방학(`vacation`), 학기 중(`semester`), 시험 기간(`exam`)의
지연 시간과 손실률을 측정해, 느려지는 구간이 와이파이인지 학교망·외부 회선인지 구분한다.

- **측정(`measure.py`)과 판정(`diagnose.py`):** Python 3.11 이상 표준 라이브러리만 사용한다.
- **그래프(`plot.py`):** `matplotlib`만 추가로 사용한다.
- **예시 파일:** `probe/examples/가상데이터_예시.csv`는 **가상 데이터**다. 실제 도서관 측정값이 아니다.

## 파일 구성

| 파일 | 역할 |
|---|---|
| `probe/measure.py` | 1회(또는 반복) 측정해 CSV에 한 줄 추가 |
| `probe/diagnose.py` | CSV를 읽어 방학 데이터 기준으로 구간별 원인 판정 |
| `probe/plot.py` | 시기별 비교 그래프, 시간대별 추이 그래프 PNG 저장 |
| `probe/requirements.txt` | `matplotlib`, `pytest` 의존성 목록 |
| `probe/examples/가상데이터_예시.csv` | **가상 데이터** (동작 확인·예시용, 실제 측정값 아님) |
| `probe/tests/` | 네트워크 없이 도는 단위 시험 (`pytest`) |

## 설치

저장소 루트에서 실행하는 것을 기준으로 한다.

측정과 판정만 할 때는 추가 설치가 필요 없다.

```bash
python3 --version   # 3.11 이상 확인
```

그래프(`plot.py`)와 단위 시험(`pytest`)을 쓸 때만 패키지를 설치한다.

```bash
python3 -m pip install -r probe/requirements.txt
```

## 맥북(macOS)에서 첫 측정

> **주의:** macOS 실기에서는 아직 실행해 확인하지 않았다. 아래 명령은 코드 구조와 macOS 명령 출력 예시를 기준으로 작성했다. 첫 실행 후 `route`, `ping`, `system_profiler` 출력 형식이 실제 macOS 버전과 맞는지 확인한다.

1. 방학 기간, 같은 자리에서 시험 측정을 1회 실행한다.

```bash
python3 probe/measure.py --period vacation --seat seat-a
```

2. 결과는 기본으로 `probe/data/measurements.csv`에 한 줄 추가된다. (`.gitignore`로 저장소에 올라가지 않는다.)
3. `portal_status`가 `logged_in`인지, `gateway_ip`와 `gw_ping_*`, `ext_ping_*`가 채워지는지 확인한다.
4. 주기적으로 재려면 `--interval`(초)과 필요하면 `--count`를 준다.

```bash
python3 probe/measure.py --period vacation --seat seat-a --interval 300 --count 12
```

5. 속도 측정은 기본으로 꺼져 있다. 필요할 때만 대상 URL을 직접 지정해 켠다. (크기는 기본 1 MiB·상한 5 MiB, 최소 간격 300초가 강제된다.)

```bash
python3 probe/measure.py --period vacation --seat seat-a --speed-test --speed-url https://<허용된-대상-URL>
```

macOS에서는 OS 버전과 위치 권한 설정에 따라 BSSID가 `<redacted>`로 가려지거나, `wdutil info`가 관리자 권한을 요구해 실패할 수 있다. 이 경우 읽지 못한 열은 빈칸으로 두고 측정은 계속한다.

## 라즈베리 파이(Linux) `systemd` timer 예시

상시 측정은 도서관·전산 부서의 **허락을 받은 뒤** 시작한다.

아래 파일 두 개를 `/etc/systemd/system/`에 둔다. 경로(`/home/pi/netauto-lab`)와 사용자(`pi`)는 환경에 맞게 바꾼다.

`/etc/systemd/system/netauto-probe.service`:

```ini
[Unit]
Description=도서관 와이파이 1회 측정
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=pi
WorkingDirectory=/home/pi/netauto-lab
ExecStart=/usr/bin/python3 /home/pi/netauto-lab/probe/measure.py --period semester --seat seat-a --output /home/pi/netauto-lab/probe/data/measurements.csv
```

`/etc/systemd/system/netauto-probe.timer`:

```ini
[Unit]
Description=5분마다 도서관 와이파이 측정 실행

[Timer]
OnBootSec=1min
OnUnitActiveSec=5min
Unit=netauto-probe.service

[Install]
WantedBy=timers.target
```

등록과 확인:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now netauto-probe.timer
systemctl list-timers netauto-probe.timer
```

## 판정과 그래프

### 판정 (`diagnose.py`)

```bash
python3 probe/diagnose.py probe/examples/가상데이터_예시.csv
python3 probe/diagnose.py probe/data/measurements.csv --seat seat-a --min-samples 20
python3 probe/diagnose.py probe/data/measurements.csv --json
```

판정 기준은 루트 `README.md`의 표를 따른다.

- 방학(`vacation`)의 로그인 상태(`logged_in`) 행 분포로 게이트웨이·외부 ping p95, 손실률, DNS, 다운로드 속도의 기준값을 계산한다.
- 방학 유효 표본이나 해당 시기의 유효 표본이 `--min-samples`(기본 20건)보다 적으면 **표본 부족으로 판정 보류**를 출력한다.
- `portal_status`가 `logged_in`이 아닌 행(`login_required`, `offline`)은 기준값 계산과 시기별 비교에서 뺀다.
- 분류 값:
  - `와이파이 구간`: 게이트웨이 ping과 외부 ping이 모두 기준보다 느리거나 손실이 큼
  - `학교망·외부 회선`: 게이트웨이 ping은 정상인데 외부 ping만 느리거나 손실이 큼
  - `DNS·로그인·속도 제한`: 두 ping은 정상인데 DNS 지연·실패 또는 다운로드 속도 저하가 나타남
  - `정상`: 기준 범위 안
  - `판정 제외`: 로그인 풀림, 연결 없음, ping 값 누락, 또는 게이트웨이만 느리고 외부는 정상인 경우(게이트웨이 ICMP 응답 지연 의심)

### 그래프 (`plot.py`)

```bash
python3 probe/plot.py probe/examples/가상데이터_예시.csv --title-note "가상 데이터"
python3 probe/plot.py probe/data/measurements.csv --output-dir probe/output
```

`period_comparison.png`(시기별 게이트웨이·외부 ping p95 중앙값/최대값과 손실률)와 `hourly_trend.png`(시간대별 추이)를 저장한다. 한글 글꼴이 없으면 자동으로 `DejaVu Sans`와 영문 라벨로 바꿔 글자가 깨지지 않게 한다.

## CSV 열 설명

| 열 | 설명 |
|---|---|
| `timestamp` | 측정 시각 (ISO 8601, 시간대 포함) |
| `period` | 시기 라벨 (`vacation`, `semester`, `exam`) |
| `seat` | 자리 라벨 (개인정보 제외) |
| `os` | 운영체제 이름 (`linux`, `darwin` 등) |
| `gateway_ip` | 자동 탐지하거나 `--gateway`로 지정한 기본 게이트웨이 IP |
| `external_host` | 외부 ping 대상 주소 (기본 `8.8.8.8`) |
| `gw_ping_avg_ms`, `median_ms`, `p95_ms`, `max_ms` | 게이트웨이 ping 지연 통계 (ms) |
| `gw_ping_loss_pct` | 게이트웨이 ping 손실률 (%) |
| `ext_ping_avg_ms`, `median_ms`, `p95_ms`, `max_ms` | 외부 ping 지연 통계 (ms) |
| `ext_ping_loss_pct` | 외부 ping 손실률 (%) |
| `dns_ms` | 도메인 조회(DNS) 걸린 시간 (ms, 기본 `example.com`) |
| `portal_status` | 캡티브 포털 상태 (`logged_in`, `login_required`, `offline`) |
| `portal_http_status` | 포털 확인 요청의 HTTP 상태 코드 (204, 302 등) |
| `rssi_dbm` | 연결된 와이파이 신호 세기 (dBm) |
| `wifi_channel` | 연결된 와이파이 채널 번호 |
| `bssid_hash` | 연결된 AP의 BSSID를 정규화해 SHA-256 앞 12자리로 해시한 값 |
| `nearby_ap_count` | 주변에서 감지된 AP 개수 |
| `download_mbps` | 속도 측정을 켰을 때의 다운로드 속도 (Mbps, 기본 빈칸) |

권한이 없거나 유선 환경이라 읽지 못한 값은 빈칸으로 남기고 측정은 계속한다.

## 개인정보와 안전 원칙

- 주변 AP의 **SSID 이름**과 다른 사람의 **MAC 주소**는 저장도 출력도 하지 않는다. 개수(`nearby_ap_count`)만 센다.
- 연결된 AP의 BSSID도 원본 주소 대신 12자리 SHA-256 해시(`bssid_hash`)만 저장한다.
- 다른 사람의 통신 패킷은 캡처하지 않는다.
- 캡티브 포털 **자동 로그인** 기능과 **비밀번호 저장** 기능은 만들지 않는다.
- 속도 측정은 기본으로 꺼져 있고, 켜더라도 작은 크기(상한 5 MiB)와 최소 간격(300초)을 강제하며 대상 URL은 사용자가 직접 지정한다.
- 실제 측정 데이터(`probe/data/`, `probe/output/`, `probe/*.csv`, `probe/*.png`)는 `.gitignore`로 저장소에 올리지 않는다.

## 한계

- **게이트웨이 ICMP 응답 지연:** 게이트웨이가 ping(ICMP) 응답의 우선순위를 낮추거나 제한하면, 와이파이가 정상이어도 게이트웨이 ping이 느리게 나와 와이파이 구간 문제처럼 보일 수 있다. 가능하면 같은 시간대의 유선 측정값과 비교한다. `diagnose.py`는 게이트웨이만 느리고 외부 ping이 정상인 행을 ICMP 지연 의심으로 분류해 판정에서 제외한다.
- **캡티브 포털:** `http://connectivitycheck.gstatic.com/generate_204`에 204가 아닌 응답이 오면 로그인 필요로 기록한다. 로그인이 풀린 측정값은 비교에서 제외한다.
- **macOS 실기 미확인:** 이 문서 작성 시점에 macOS 실기 시험은 하지 못했다. Linux 컨테이너와 모의 출력 단위 시험으로 동작을 확인했다.
- **Linux 컨테이너 환경:** 일반 Docker 컨테이너는 무선 장치가 없으므로 `rssi_dbm`, `wifi_channel`, `bssid_hash`, `nearby_ap_count`는 빈칸으로 기록된다.
- **예시 데이터:** `probe/examples/가상데이터_예시.csv`는 코드 검증과 사용 예시를 위해 만든 **가상 데이터**다. 실제 도서관 상태에 대한 근거로 쓰지 않는다.

## 단위 시험

```bash
python3 -m pytest probe/tests -v
```
