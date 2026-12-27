# 도서관 와이파이 측정 프로그램 (`probe`)

같은 장비로 같은 자리에서 방학(`vacation`), 학기 중(`semester`), 시험 기간(`exam`)의
지연 시간과 손실률을 측정해, 느려지는 구간이 와이파이인지 학교망·외부 회선인지 구분한다.

- **측정(`measure.py`)과 판정(`diagnose.py`):** Python 3.11 이상 표준 라이브러리만 사용한다.
- **그래프(`plot.py`):** `matplotlib`만 추가로 사용한다.
- **지원 OS (`measure.py`):** macOS(`darwin`)와 Linux만 지원한다. Windows처럼 지원하지 않는 OS에서는 빈 값을 쌓지 않고 안내 메시지를 출력한 뒤 종료한다.
- **예시 파일:** `probe/examples/virtual_sample.csv`는 **가상 데이터**다. 실제 도서관 측정값이 아니다.

## 파일 구성

| 파일 | 역할 |
|---|---|
| `probe/measure.py` | 1회(또는 반복) 측정해 CSV에 한 줄 추가 |
| `probe/diagnose.py` | CSV를 읽어 방학 데이터 기준으로 구간별 원인 판정 |
| `probe/plot.py` | 시기별 비교 그래프, 시간대별 추이 그래프 PNG 저장 |
| `probe/requirements.txt` | `matplotlib`, `pytest` 의존성 목록 |
| `probe/examples/virtual_sample.csv` | **가상 데이터** (동작 확인·예시용, 실제 측정값 아님) |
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

> **확인 범위:** 맥북 한 대에서 실행해 게이트웨이·외부 ping, DNS, 로그인 상태, SNR, 주변 AP 개수가 기록되는 것을 확인했다. macOS 버전에 따라 명령 출력이 다를 수 있으니 첫 실행 뒤 값이 채워졌는지 본다.

1. 방학 기간, 같은 자리에서 시험 측정을 1회 실행한다. 기본 ping은 대상당 20회이며, 정상 응답 시 약 20초 걸린다(전부 응답이 없으면 응답 제한 시간에 따라 최대 약 69초까지 걸릴 수 있다).

```bash
python3 probe/measure.py --period vacation --seat seat-a
```

2. 결과는 기본으로 `probe/data/measurements.csv`에 한 줄 추가된다. (`.gitignore`로 저장소에 올라가지 않는다.)
3. `portal_status`가 `logged_in`인지, `gateway_ip`와 `gw_ping_*`, `ext_ping_*`가 채워지는지 확인한다.
4. 주기적으로 재려면 `--interval`(초, 최소 60초)과 필요하면 `--count`를 준다.

```bash
python3 probe/measure.py --period vacation --seat seat-a --interval 300 --count 12
```

5. 속도 측정은 기본으로 꺼져 있다. 필요할 때만 대상 URL을 직접 지정해 켠다. (크기는 기본 1 MiB·상한 5 MiB, 최소 간격 300초가 강제된다. 실패한 시도도 `speed_test_status=failed`로 남겨 다음 실행에서 최소 간격 동안 다시 시도하지 않는다.)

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

### 라즈베리 파이 와이파이 절전 끄기

와이파이 절전(`power_save on`)이 켜져 있으면 무선 칩이 잠들었다 깨어나면서 ping이 실제보다 느리게 보일 수 있다. `measure.py`는 절전 상태를 바꾸지 않고 읽기만 하며, `on`이면 실행 요약에 한 번 안내한다.

지금 바로 끄기(재부팅하면 원래대로 돌아갈 수 있다):

```bash
sudo iw dev wlan0 set power_save off
iw dev wlan0 get power_save   # Power save: off 확인
```

재부팅 뒤에도 유지하기:

- **Raspberry Pi OS Bookworm 이후(NetworkManager 사용):** `/etc/NetworkManager/conf.d/powersave.conf` 파일을 만들어 아래 내용을 적고 `sudo systemctl restart NetworkManager`를 실행한다.

```ini
[connection]
wifi.powersave = 2
```

  (`2`는 절전 끔, `3`은 절전 켬이다.)

- **구버전 Raspberry Pi OS(dhcpcd 사용):** 부팅 시 `iw dev wlan0 set power_save off`를 실행하는 `systemd` 서비스(`/etc/systemd/system/wifi-powersave-off.service`)를 등록한다.

```ini
[Unit]
Description=Disable WiFi Power Saving
After=sys-subsystem-net-devices-wlan0.device

[Service]
Type=oneshot
ExecStart=/usr/sbin/iw dev wlan0 set power_save off
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
```

  ```bash
  sudo systemctl daemon-reload
  sudo systemctl enable --now wifi-powersave-off.service
  ```

> **주의:** 라즈베리 파이 실기에서는 아직 확인하지 않았다. 재부팅 뒤 `iw dev wlan0 get power_save`로 `off`가 유지되는지 직접 확인한다.

## 판정과 그래프

### 판정 (`diagnose.py`)

```bash
python3 probe/diagnose.py probe/examples/virtual_sample.csv
python3 probe/diagnose.py probe/data/measurements.csv --seat seat-a --min-samples 20
python3 probe/diagnose.py probe/data/measurements.csv --json
```

판정 기준은 루트 `README.md`의 표를 따른다.

- **기준값 계산:** 방학(`vacation`)의 로그인 상태(`logged_in`) 행 분포만 사용한다.
- **표본 부족 보류:** 방학 유효 표본이나 해당 시기의 판정 대상 표본이 `--min-samples`(기본 20건)보다 적으면 **표본 부족으로 판정 보류**를 출력한다.
- **`login_required` 제외:** 로그인이 풀린 행(`login_required`)은 기준값 계산과 시기별 비교에서 뺀다.
- **무선 혼잡 참고 지표:** 시기별로 `channel_util_pct`, `ap_station_count`, `snr_db`의 중앙값과 값이 있는 표본 수(`n`)를 함께 보여 준다(JSON 포함). 판정 규칙과 기준값은 바꾸지 않으며 참고 정보로만 쓴다.
- **절전 상태 경고:** 데이터에 `wifi_power_save=on`이 있거나 `on`/`off`가 섞여 있으면 ping이 실제보다 느리게 보여 비교가 왜곡될 수 있다고 경고한다.
- **`offline` 장애 보존:** 혼잡으로 포털 확인만 시간 초과된 장애가 통계에서 빠지지 않도록 `offline` 행을 모두 제외하지 않고 ping 결과로 판정한다.
  - 게이트웨이 ping과 외부 ping이 모두 느리거나 실패 → `와이파이 구간`
  - 게이트웨이 ping은 정상인데 외부 ping만 느리거나 실패 → `학교망·외부 회선`
  - 두 ping은 정상인데 포털 확인만 실패 → `DNS·로그인·속도 제한`
  - 게이트웨이 자체를 못 찾은 행(또는 `offline`인데 ping 결과도 없는 행) → 원인을 단정하지 않고 `연결 없음`으로 따로 집계해 시기별 건수와 비율(%)을 보고한다.
- **여러 조건 혼재 경고:** `--seat` 없이 여러 자리가 섞여 있으면 경고하고 자리별로 기준값을 따로 계산해 보여 준다. 여러 운영체제(`os`)가 섞여 있어도 경고한다.
- **분류 값:**
  - `와이파이 구간`: 게이트웨이 ping과 외부 ping이 모두 기준보다 느리거나 손실이 큼
  - `학교망·외부 회선`: 게이트웨이 ping은 정상인데 외부 ping만 느리거나 손실이 큼
  - `DNS·로그인·속도 제한`: 두 ping은 정상인데 DNS 지연·실패, 다운로드 속도 저하, 또는 포털 확인 실패
  - `정상`: 기준 범위 안
  - `연결 없음`: 게이트웨이 미탐지 등 연결 자체를 확인하지 못한 `offline` 행 (별도 건수·비율 보고)
  - `판정 제외`: 로그인 풀림(`login_required`), `logged_in`인데 ping 값 누락, 또는 게이트웨이만 느리고 외부는 정상인 경우(게이트웨이 ICMP 응답 지연 의심)

### 경험적 기준값과 기본 설정

아래 식과 숫자는 측정 환경에 맞춰 **경험적으로 정한 기본값**이다. 절대 기준이 아니므로 방학 데이터가 충분히 쌓인 뒤 분포를 보고 조정한다.

| 항목 | 식 / 기본값 | 이유 |
|---|---|---|
| 게이트웨이·외부 ping 횟수 | 기본 `20`회 | 5회면 1개 손실이 20%이고 p95가 최댓값에 가까워지므로 20회로 늘림 |
| ping 1회 응답 제한 | 기본 `2.0`초 (`proc_timeout`: `max(10, count*(timeout+1.2)+5)`초) | 20회 측정이 손실이 많아도 중간에 잘리지 않도록 여유 확보 |
| 반복 측정 최소 간격 (`--interval`) | 최소 `60`초 | 지나치게 잦은 측정으로 망에 부담을 주지 않도록 제한 |
| 지연 느림 기준 (게이트웨이·외부) | `max(방학_p95의_95백분위 * 1.5, 방학_p95_중앙값 + 10.0 ms)` | 값이 작을 때의 미세한 흔들림으로 오판하지 않도록 하한 `+10 ms` 적용 |
| 중앙값 느림 기준 (게이트웨이·외부) | `max(방학_중앙값의_95백분위 * 1.5, 방학_중앙값의_중앙값 + 10.0 ms)` | 방학에도 ping이 가끔 튀면 p95 기준이 크게 올라가 계속 느린 상태를 놓칠 수 있다. 중앙값은 몇 번 튀어도 거의 변하지 않으므로, p95와 중앙값 중 **하나라도** 기준을 넘으면 느림으로 본다. 중앙값이 없는 데이터는 p95만 쓴다 |
| 손실률 느림 기준 (게이트웨이·외부) | `max(방학_손실률_95백분위 + 2.0%, 5.0%)` (초과 `>` 판정) | 기본 20회에서 1개 손실이 5.0%이므로 우연한 1개 손실만으로 느림 판정이 나지 않게 하한 `5.0%` 적용(2개 이상 10%+부터 느림) |
| DNS 지연 기준 | `max(방학_DNS_95백분위 * 2.0, 방학_DNS_중앙값 + 50.0 ms)` | DNS 캐시 유무에 따른 편차를 감안한 여유 |
| 다운로드 속도 저하 기준 | `방학_속도_하위25% * 0.5` | 속도 데이터가 있을 때만 적용 |
| 시기 대표 판정 비율 | 이상 판정 합계 `/ 판정 대상 >= 25%` (`0.25`) | 일시적 튐 몇 건이 아니라 일정 비율 이상일 때 시기 이상으로 판정 |
| 최소 유효 표본 수 (`--min-samples`) | 기본 `20`건 | 표본이 너무 적을 때의 섣부른 판정 방지 |
| 속도 측정 제한 | 기본 꺼짐, 기본 `1 MiB`, 상한 `5 MiB`, 최소 간격 `300`초 | 망 부담 방지. 실패한 시도도 최소 간격에 포함 |

### 그래프 (`plot.py`)

```bash
python3 probe/plot.py probe/examples/virtual_sample.csv --title-note "가상 데이터"
python3 probe/plot.py probe/data/measurements.csv --output-dir probe/output
```

`period_comparison.png`(시기별 게이트웨이·외부 ping p95 중앙값/최대값과 손실률)와 `hourly_trend.png`(시간대별 추이)를 저장한다. `login_required` 행만 제외하고 ping 값이 있는 `offline` 장애 행은 그래프에 남긴다. 한글 글꼴이 없으면 자동으로 `DejaVu Sans`와 영문 라벨로 바꿔 글자가 깨지지 않게 한다.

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
| `bssid_hash` | 연결된 AP의 BSSID를 정규화해 SHA-256 앞 12자리로 가명 처리한 값 |
| `nearby_ap_count` | 주변에서 감지된 AP 개수 |
| `download_mbps` | 속도 측정을 켰을 때의 다운로드 속도 (Mbps, 기본 빈칸) |
| `speed_test_status` | 속도 측정 시도 결과 (`ok`, `failed`, 시도 안 함이면 빈칸) |
| `noise_dbm` | 잡음 세기 (dBm). Linux는 `iw dev <if> survey dump`의 `[in use]` 채널, macOS는 `system_profiler`의 `Signal / Noise`. `0`, `-256`, `-128` 등 잘못된 값은 버림 |
| `snr_db` | 신호 대 잡음비 (`rssi_dbm - noise_dbm`, dB). 두 값이 모두 유효할 때만 계산 |
| `channel_util_pct` | 연결된 AP(`-- associated`)의 BSS Load 채널 사용률 (`n/255`를 `%`로 변환). Linux `scan dump`의 `last seen`이 60초를 넘거나 없으면 빈칸 |
| `ap_station_count` | 연결된 AP(`-- associated`)의 BSS Load 접속 기기 수. 다른 AP의 값은 읽지도 저장하지도 않음 |
| `wifi_power_save` | 와이파이 절전 상태 (`on` / `off`). Linux는 `iw dev <if> get power_save` |

권한이 없거나 유선 환경이라 읽지 못한 값은 빈칸으로 남기고 측정은 계속한다.

### 옛 CSV 호환

- 기존 CSV 머리글이 현재 열 목록의 부분집합이면 측정 결과를 쓰기 전에 `.bak` 사본을 남기고, 임시 파일과 `os.replace`로 새 머리글에 맞춰 안전하게 변환한 뒤 이어 쓴다. 옛 행의 새 열은 빈칸으로 채운다.
- 알 수 없는 열 이름이나 중복 열이 있는 CSV는 원본을 건드리지 않고 측정 전에 오류로 종료한다.
- `diagnose.py`와 `plot.py`는 새 열이 없는 옛 CSV(`labs/05-congestion/results/*/probe*.csv` 포함)도 그대로 읽는다.

## 개인정보와 안전 원칙

- 주변 AP의 **SSID 이름**과 다른 사람의 **MAC 주소**는 저장도 출력도 하지 않는다. 개수(`nearby_ap_count`)만 센다.
- `scan dump` 출력은 메모리에서만 읽고, 다른 AP의 SSID·BSSID·BSS Load(기기 수·채널 사용률)는 저장도 출력도 하지 않는다.
- 연결된 AP의 BSSID도 원본 주소 대신 12자리 SHA-256 해시(`bssid_hash`)만 저장한다.
- **`bssid_hash`는 가명 처리다:** 솔트 없는 SHA-256 앞 12자리이고, MAC 주소(특히 제조사 OUI) 공간은 크지 않아 무차별 대입으로 원래 주소를 추측할 수 있다. 따라서 되돌릴 수 없는 익명화가 아니라 **가명 처리(pseudonymization)**로 취급하고, 원본 CSV는 `.gitignore`로 저장소에 올리지 않는다.
- 다른 사람의 통신 패킷은 캡처하지 않는다.
- 캡티브 포털 **자동 로그인** 기능과 **비밀번호 저장** 기능은 만들지 않는다.
- 속도 측정은 기본으로 꺼져 있고, 켜더라도 작은 크기(상한 5 MiB)와 최소 간격(300초)을 강제하며 대상 URL은 사용자가 직접 지정한다. 실패한 시도도 최소 간격에 포함한다.
- 실제 측정 데이터(`probe/data/`, `probe/output/`, `probe/*.csv`, `probe/*.png`)는 `.gitignore`로 저장소에 올리지 않는다.

## 한계

- **게이트웨이 ICMP 응답 지연:** 게이트웨이가 ping(ICMP) 응답의 우선순위를 낮추거나 제한하면, 와이파이가 정상이어도 게이트웨이 ping이 느리게 나와 와이파이 구간 문제처럼 보일 수 있다. 가능하면 같은 시간대의 유선 측정값과 비교한다. `diagnose.py`는 게이트웨이만 느리고 외부 ping이 정상인 행을 ICMP 지연 의심으로 분류해 판정에서 제외한다.
- **DNS 캐시 영향:** `dns_ms`는 운영체제, 공유기, 학교 DNS 서버의 캐시 상태(캐시 적중/미스)에 크게 좌우되므로, 값의 변화만으로 DNS 장애를 단정하지 않고 추세와 실패 여부를 함께 본다.
- **주변 AP 개수 기준 차이:** `nearby_ap_count`는 운영체제와 도구마다 세는 단위가 다를 수 있다. Linux(`nmcli`, `iw`)는 보통 BSSID(라디오) 단위로 세고, macOS(`system_profiler`)는 출력 항목(SSID 묶음 또는 `<redacted>` 항목) 단위로 세므로 서로 다른 OS의 숫자를 직접 비교하지 않는다.
- **캡티브 포털:** `http://connectivitycheck.gstatic.com/generate_204`에 204가 아닌 응답이 오면 로그인 필요(`login_required`)로 기록한다. `login_required` 행만 비교에서 제외하고, 시간 초과 등 `offline` 행은 장애 누락을 막기 위해 ping 결과로 판정하거나 게이트웨이 미탐지 시 `연결 없음`으로 따로 센다.
- **macOS 확인 범위:** 맥북 한 대에서 기본 측정만 확인했다. 다른 macOS 버전, 반복 측정, 속도 측정은 실기에서 확인하지 못했다.
- **macOS 무선 혼잡 정보 한계:** macOS에서는 비권한 기본 명령(`system_profiler SPAirPortDataType`) 출력에 BSS Load(채널 사용률·접속 기기 수)와 절전 상태가 없으므로 `channel_util_pct`, `ap_station_count`, `wifi_power_save`는 빈칸으로 둔다.
- **실제 무선 장비 미확인:** 라즈베리 파이 등 실제 Linux 무선 장비에서는 아직 실행해 확인하지 못했다. `iw` 공식 소스(`scan.c`, `survey.c`, `ps.c`)와 공식 문서 형식에 맞춘 모의 출력 단위 시험 및 무선 장치 없는 Docker 컨테이너로만 확인했다.
- **BSS Load와 `scan dump` 한계:** AP가 BSS Load를 알리지 않거나, 드라이버의 `scan dump` 결과가 오래되었거나(60초 초과), 권한이 없으면 `channel_util_pct`, `ap_station_count`는 빈칸으로 남는다. NetworkManager를 쓰면 `nmcli`가 필요할 때 새로 스캔하므로 그 뒤에 `scan dump`를 읽는다. `systemd` 서비스로 돌릴 때는 `nmcli`에 스캔 권한이 없을 수 있으니, 첫 측정에서 두 열이 채워지는지 확인한다. 새 스캔은 채널을 옮겨 다녀 ping을 느리게 할 수 있어 ping이 끝난 뒤에만 하고, 예비 주변 AP 수 확인용 `iw ... scan`도 ping이 모두 끝난 뒤에만(권한이 있을 때만) 시도한다.
- **잡음 값 미지원:** 무선 드라이버가 `survey dump`의 `[in use]` 채널 잡음(`noise`)을 지원하지 않거나 `0`, `-256` 같은 잘못된 값을 주면 `noise_dbm`과 `snr_db`는 빈칸으로 남는다.
- **Linux 컨테이너 환경:** 일반 Docker 컨테이너는 무선 장치가 없으므로 무선 관련 열(`rssi_dbm`, `wifi_channel`, `bssid_hash`, `nearby_ap_count`, `noise_dbm`, `snr_db`, `channel_util_pct`, `ap_station_count`, `wifi_power_save`)은 빈칸으로 기록된다.
- **예시 데이터:** `probe/examples/virtual_sample.csv`는 코드 검증과 사용 예시를 위해 만든 **가상 데이터**다. 실제 도서관 상태에 대한 근거로 쓰지 않는다.

## 단위 시험

```bash
python3 -m pytest probe/tests -v
```
