#!/usr/bin/env python3
"""도서관 와이파이 구간별 측정 스크립트.

한 번 실행하면 게이트웨이 ping, 외부 ping, DNS 조회 시간, 캡티브 포털 상태,
가능한 무선 정보(신호 세기, 채널, 연결 AP의 BSSID 해시, 주변 AP 개수)를 모아
CSV 파일에 한 줄 추가한다.

표준 라이브러리만 사용하며 Python 3.11 이상에서 동작한다.
주변 SSID 이름과 다른 사람의 MAC 주소는 저장도 출력도 하지 않는다.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
import http.client
import math
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_EXTERNAL_HOST = "8.8.8.8"
DEFAULT_DNS_HOST = "example.com"
DEFAULT_PORTAL_URL = "http://connectivitycheck.gstatic.com/generate_204"
DEFAULT_OUTPUT_PATH = Path("probe/data/measurements.csv")
DEFAULT_PING_COUNT = 20
DEFAULT_PING_TIMEOUT_SEC = 2.0
DEFAULT_DNS_TIMEOUT_SEC = 5.0
DEFAULT_PORTAL_TIMEOUT_SEC = 5.0
DEFAULT_SPEED_TIMEOUT_SEC = 15.0

# 반복 측정 간격 하한(망 부담 방지).
MIN_INTERVAL_SEC = 60.0

# 지원하는 운영체제. Windows 등은 ping/route 형식이 달라 빈 값이 쌓이므로 실행을 막는다.
SUPPORTED_OSES = ("linux", "darwin")

# 속도 측정은 망에 부담을 주므로 기본으로 꺼 두고, 켜도 작은 크기와 최소 간격을 강제한다.
DEFAULT_SPEED_MAX_BYTES = 1 * 1024 * 1024  # 1 MiB
HARD_SPEED_MAX_BYTES = 5 * 1024 * 1024  # 5 MiB 상한
MIN_SPEED_INTERVAL_SEC = 300.0  # 최소 5분 간격

# scan dump에 저장된 BSS Load가 이 시간보다 오래되었으면 빈칸으로 둔다.
MAX_SCAN_AGE_SEC = 60.0

VALID_PERIODS = ("vacation", "semester", "exam")

LEGACY_CSV_COLUMNS = [
    "timestamp",
    "period",
    "seat",
    "os",
    "gateway_ip",
    "external_host",
    "gw_ping_avg_ms",
    "gw_ping_median_ms",
    "gw_ping_p95_ms",
    "gw_ping_max_ms",
    "gw_ping_loss_pct",
    "ext_ping_avg_ms",
    "ext_ping_median_ms",
    "ext_ping_p95_ms",
    "ext_ping_max_ms",
    "ext_ping_loss_pct",
    "dns_ms",
    "portal_status",
    "portal_http_status",
    "rssi_dbm",
    "wifi_channel",
    "bssid_hash",
    "nearby_ap_count",
    "download_mbps",
    "speed_test_status",
]

NEW_CSV_COLUMNS = [
    "noise_dbm",
    "snr_db",
    "channel_util_pct",
    "ap_station_count",
    "wifi_power_save",
]

CSV_COLUMNS = [*LEGACY_CSV_COLUMNS, *NEW_CSV_COLUMNS]

# 출력에서 MAC 주소 형식을 찾을 때 쓴다(연결된 AP의 BSSID를 즉시 해시하기 위한 용도).
_MAC_RE = re.compile(r"(?:[0-9a-fA-F]{1,2}:){5}[0-9a-fA-F]{1,2}")
_PING_TIME_RE = re.compile(r"time\s*[=<]\s*([0-9]+(?:\.[0-9]+)?)\s*ms", re.IGNORECASE)
_PING_SUMMARY_RE = re.compile(
    r"(\d+)\s+packets?\s+transmitted,\s+(\d+)\s+(?:packets?\s+)?received.*?"
    r"([0-9]+(?:\.[0-9]+)?)%\s+packet\s+loss",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PingStats:
    """단일 대상에 대한 ping 통계."""

    avg_ms: float | None = None
    median_ms: float | None = None
    p95_ms: float | None = None
    max_ms: float | None = None
    loss_pct: float | None = None


@dataclass(frozen=True)
class WifiInfo:
    """무선 연결 상태. 개인정보 보호를 위해 SSID와 원본 BSSID는 담지 않는다."""

    rssi_dbm: int | None = None
    wifi_channel: int | None = None
    bssid_hash: str | None = None
    nearby_ap_count: int | None = None
    noise_dbm: int | None = None
    snr_db: int | None = None
    channel_util_pct: float | None = None
    ap_station_count: int | None = None
    wifi_power_save: str | None = None


def _validate_noise_dbm(value: int | None) -> int | None:
    """잡음 세기(dBm)가 유효한 음수 범위인지 검사한다.

    드라이버 미지원 시 0이나 -256 같은 잘못된 값이 나올 수 있으므로 버린다.
    """
    if value is None:
        return None
    if -127 <= value < 0:
        return value
    return None


def _compute_snr_db(rssi_dbm: int | None, noise_dbm: int | None) -> int | None:
    """신호 세기와 잡음 세기가 모두 있을 때만 SNR(dB)을 계산한다."""
    if rssi_dbm is None or noise_dbm is None:
        return None
    return rssi_dbm - noise_dbm


def _current_boottime_sec() -> float | None:
    """Linux CLOCK_BOOTTIME 값을 초 단위로 돌려준다. 지원하지 않으면 None."""
    clock_id = getattr(time, "CLOCK_BOOTTIME", None)
    if clock_id is None:
        return None
    try:
        return time.clock_gettime(clock_id)
    except OSError:
        return None


CommandRunner = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]


def _default_run_cmd(cmd: Sequence[str], timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    """외부 명령을 실행하고 표준 출력·오류를 문자열로 돌려준다."""
    return subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def hash_bssid(bssid: str | None) -> str | None:
    """연결된 AP의 BSSID를 정규화해 12자리 SHA-256 해시로 바꾼다.

    원본 MAC 주소 대신 해시만 저장하면 같은 AP에 붙어 있었는지 비교하면서도
    장비 식별 주소를 직접 남기지 않는다.
    """
    if not bssid:
        return None
    cleaned = bssid.strip().lower()
    if not cleaned or "redacted" in cleaned or cleaned == "00:00:00:00:00:00":
        return None
    if not _MAC_RE.fullmatch(cleaned):
        return None
    # macOS 출력은 0:a:1b:... 처럼 한 자리 16진수가 나올 수 있어 두 자리로 맞춘다.
    normalized = ":".join(part.zfill(2) for part in cleaned.split(":"))
    if normalized == "00:00:00:00:00:00":
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def frequency_to_channel(freq_mhz: float | int | None) -> int | None:
    """무선 주파수(MHz)를 와이파이 채널 번호로 바꾼다."""
    if freq_mhz is None:
        return None
    freq = int(round(float(freq_mhz)))
    if 2412 <= freq <= 2472:
        return (freq - 2407) // 5
    if freq == 2484:
        return 14
    if 5000 <= freq <= 5895:
        return (freq - 5000) // 5
    if 5955 <= freq <= 7115:
        return (freq - 5950) // 5
    return None


def compute_percentile(values: Sequence[float], pct: float) -> float:
    """정렬된 값의 선형 보간 백분위수를 구한다."""
    if not values:
        raise ValueError("values must not be empty")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return float(ordered[low])
    weight = pos - low
    return float(ordered[low] * (1.0 - weight) + ordered[high] * weight)


def parse_default_gateway_linux_ip(output: str) -> tuple[str | None, str | None]:
    """Linux `ip route show default` 출력에서 기본 게이트웨이와 인터페이스를 뽑는다."""
    for line in output.splitlines():
        tokens = line.strip().split()
        if not tokens or tokens[0] != "default":
            continue
        gw: str | None = None
        iface: str | None = None
        if "via" in tokens:
            idx = tokens.index("via")
            if idx + 1 < len(tokens):
                gw = tokens[idx + 1]
        if "dev" in tokens:
            idx = tokens.index("dev")
            if idx + 1 < len(tokens):
                iface = tokens[idx + 1]
        if gw or iface:
            return gw, iface
    return None, None


def parse_default_gateway_proc_route(content: str) -> tuple[str | None, str | None]:
    """Linux `/proc/net/route`에서 기본 게이트웨이(목적지 00000000)를 읽는다.

    `ip` 명령이 없는 최소 컨테이너에서도 동작하도록 예비 수단으로 둔다.
    """
    for line in content.splitlines()[1:]:
        cols = line.strip().split()
        if len(cols) < 3:
            continue
        iface, destination, gateway_hex = cols[0], cols[1], cols[2]
        if destination != "00000000":
            continue
        try:
            raw = bytes.fromhex(gateway_hex)
            if len(raw) != 4:
                continue
            # 리눅스 /proc/net/route의 IPv4 16진수는 리틀 엔디언이다.
            octets = list(reversed(raw))
            if octets == [0, 0, 0, 0]:
                continue
            gw = ".".join(str(b) for b in octets)
            return gw, iface
        except ValueError:
            continue
    return None, None


def parse_default_gateway_macos(output: str) -> tuple[str | None, str | None]:
    """macOS `route -n get default` 출력에서 기본 게이트웨이와 인터페이스를 뽑는다."""
    gw: str | None = None
    iface: str | None = None
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("gateway:"):
            candidate = stripped.split(":", 1)[1].strip()
            if candidate:
                gw = candidate
        elif stripped.startswith("interface:"):
            candidate = stripped.split(":", 1)[1].strip()
            if candidate:
                iface = candidate
    return gw, iface


def detect_default_gateway(
    os_name: str | None = None,
    run_cmd: CommandRunner = _default_run_cmd,
    proc_route_path: Path = Path("/proc/net/route"),
) -> tuple[str | None, str | None]:
    """운영체제에 맞는 방법으로 기본 게이트웨이 IP와 인터페이스 이름을 찾는다."""
    system = (os_name or platform.system()).lower()
    if system == "darwin":
        try:
            proc = run_cmd(["route", "-n", "get", "default"], 5.0)
            if proc.returncode == 0:
                return parse_default_gateway_macos(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            return None, None
        return None, None

    if system == "linux":
        try:
            proc = run_cmd(["ip", "route", "show", "default"], 5.0)
            if proc.returncode == 0:
                gw, iface = parse_default_gateway_linux_ip(proc.stdout)
                if gw or iface:
                    return gw, iface
        except (OSError, subprocess.SubprocessError):
            pass

        try:
            if proc_route_path.exists():
                content = proc_route_path.read_text(encoding="utf-8", errors="replace")
                return parse_default_gateway_proc_route(content)
        except OSError:
            pass
        return None, None

    return None, None


def build_ping_command(
    host: str,
    count: int = DEFAULT_PING_COUNT,
    timeout_sec: float = DEFAULT_PING_TIMEOUT_SEC,
    os_name: str | None = None,
) -> list[str]:
    """macOS와 Linux(iputils·BusyBox)에서 공통으로 안전하게 도는 ping 명령을 만든다."""
    system = (os_name or platform.system()).lower()
    if system == "darwin":
        # macOS ping의 -W 단위는 밀리초다.
        timeout_ms = max(100, int(round(timeout_sec * 1000)))
        return ["ping", "-c", str(count), "-W", str(timeout_ms), host]
    # Linux iputils ping과 BusyBox ping의 -W 단위는 초다.
    timeout_int = max(1, int(round(timeout_sec)))
    return ["ping", "-c", str(count), "-W", str(timeout_int), host]


def parse_ping_output(output: str, expected_count: int | None = None) -> PingStats:
    """macOS, Linux iputils, Linux BusyBox의 ping 출력에서 통계 값을 뽑는다."""
    rtts = [float(match.group(1)) for match in _PING_TIME_RE.finditer(output)]

    loss_pct: float | None = None
    transmitted: int | None = None
    received: int | None = None

    summary_match = _PING_SUMMARY_RE.search(output)
    if summary_match:
        transmitted = int(summary_match.group(1))
        received = int(summary_match.group(2))
        loss_pct = float(summary_match.group(3))

    if not rtts:
        if loss_pct is not None:
            return PingStats(loss_pct=round(loss_pct, 2))
        if transmitted is not None and transmitted > 0 and received == 0:
            return PingStats(loss_pct=100.0)
        return PingStats()

    if loss_pct is None and expected_count and expected_count > 0:
        lost = max(0, expected_count - len(rtts))
        loss_pct = (lost / expected_count) * 100.0

    return PingStats(
        avg_ms=round(statistics.fmean(rtts), 3),
        median_ms=round(statistics.median(rtts), 3),
        p95_ms=round(compute_percentile(rtts, 95.0), 3),
        max_ms=round(max(rtts), 3),
        loss_pct=round(loss_pct, 2) if loss_pct is not None else None,
    )


def run_ping(
    host: str | None,
    count: int = DEFAULT_PING_COUNT,
    timeout_sec: float = DEFAULT_PING_TIMEOUT_SEC,
    os_name: str | None = None,
    run_cmd: CommandRunner = _default_run_cmd,
) -> PingStats:
    """대상 호스트에 ping을 보내고 통계를 돌려준다. 실패해도 예외를 올리지 않는다."""
    if not host:
        return PingStats()
    cmd = build_ping_command(host=host, count=count, timeout_sec=timeout_sec, os_name=os_name)
    proc_timeout = max(5.0, count * (timeout_sec + 1.2) + 5.0)
    try:
        proc = run_cmd(cmd, proc_timeout)
    except subprocess.TimeoutExpired:
        return PingStats(loss_pct=100.0)
    except (OSError, subprocess.SubprocessError):
        return PingStats()

    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    stats = parse_ping_output(combined, expected_count=count)
    if stats.loss_pct is None and proc.returncode != 0 and stats.avg_ms is None:
        # 대상 도달 불가 등으로 응답을 하나도 받지 못한 경우다.
        if "transmitted" in combined.lower() or "unreachable" in combined.lower():
            return PingStats(loss_pct=100.0)
    return stats


def run_parallel_pings(
    gateway_ip: str | None,
    external_host: str,
    count: int = DEFAULT_PING_COUNT,
    timeout_sec: float = DEFAULT_PING_TIMEOUT_SEC,
    os_name: str | None = None,
    run_cmd: CommandRunner = _default_run_cmd,
) -> tuple[PingStats, PingStats]:
    """게이트웨이 ping과 외부 ping을 같은 시각에 병렬로 보낸다.

    시간차가 생기면 순간 혼잡을 잘못 비교할 수 있으므로 두 ping을 동시에 시작한다.
    """
    if not gateway_ip:
        ext_stats = run_ping(
            external_host,
            count=count,
            timeout_sec=timeout_sec,
            os_name=os_name,
            run_cmd=run_cmd,
        )
        return PingStats(), ext_stats

    with ThreadPoolExecutor(max_workers=2) as pool:
        gw_future = pool.submit(
            run_ping,
            gateway_ip,
            count,
            timeout_sec,
            os_name,
            run_cmd,
        )
        ext_future = pool.submit(
            run_ping,
            external_host,
            count,
            timeout_sec,
            os_name,
            run_cmd,
        )
        return gw_future.result(), ext_future.result()


def measure_dns_ms(
    host: str = DEFAULT_DNS_HOST,
    timeout_sec: float = DEFAULT_DNS_TIMEOUT_SEC,
    resolver: Callable[[str, None], Any] = socket.getaddrinfo,
) -> float | None:
    """도메인 이름 조회(DNS)에 걸린 시간을 밀리초로 잰다."""
    if not host:
        return None

    def _resolve() -> float:
        start = time.perf_counter()
        resolver(host, None)
        return (time.perf_counter() - start) * 1000.0

    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(_resolve)
    try:
        elapsed = future.result(timeout=timeout_sec)
        return round(elapsed, 3)
    except (FutureTimeoutError, OSError):
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """캡티브 포털의 302 리다이렉트를 따라가지 않고 상태 코드를 그대로 잡는다."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def check_portal_status(
    url: str = DEFAULT_PORTAL_URL,
    timeout_sec: float = DEFAULT_PORTAL_TIMEOUT_SEC,
    opener: urllib.request.OpenerDirector | None = None,
) -> tuple[str, int | None]:
    """캡티브 포털 로그인 상태를 확인한다.

    - HTTP 204: logged_in (로그인됨)
    - 그 외 HTTP 응답(302 리다이렉트, 200 포털 페이지 등): login_required (로그인 필요)
    - 요청 실패(시간 초과, 연결 오류 등): offline (연결 없음)
    """
    active_opener = opener or urllib.request.build_opener(_NoRedirectHandler())
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "netauto-lab-probe/1.0"},
        method="GET",
    )
    try:
        with active_opener.open(request, timeout=timeout_sec) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            if status == 204:
                return "logged_in", 204
            return "login_required", int(status) if status is not None else None
    except urllib.error.HTTPError as err:
        # 302 리다이렉트나 511 등은 HTTP 응답이 온 것이므로 로그인 필요로 본다.
        return "login_required", int(err.code)
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        return "offline", None


def parse_linux_iw_link(output: str) -> tuple[int | None, int | None, str | None]:
    """Linux `iw dev <iface> link` 출력에서 신호 세기, 채널, BSSID 해시를 뽑는다.

    SSID 줄은 읽지도 저장하지도 않는다.
    """
    if "not connected" in output.lower():
        return None, None, None

    rssi_dbm: int | None = None
    channel: int | None = None
    bssid_hashed: str | None = None

    for line in output.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("connected to "):
            match = _MAC_RE.search(stripped)
            if match:
                bssid_hashed = hash_bssid(match.group(0))
        elif stripped.lower().startswith("freq:"):
            freq_match = re.search(r"freq:\s*([0-9]+(?:\.[0-9]+)?)", stripped, re.IGNORECASE)
            if freq_match:
                channel = frequency_to_channel(float(freq_match.group(1)))
        elif stripped.lower().startswith("signal:"):
            sig_match = re.search(r"signal:\s*(-?\d+)\s*dBm", stripped, re.IGNORECASE)
            if sig_match:
                rssi_dbm = int(sig_match.group(1))

    return rssi_dbm, channel, bssid_hashed


def parse_linux_iw_power_save(output: str) -> str | None:
    """Linux `iw dev <iface> get power_save` 출력에서 on/off 상태를 읽는다.

    형식 근거: iw 소스 ps.c (`Power save: on` / `Power save: off`).
    """
    match = re.search(r"^\s*Power save:\s*(on|off)\s*$", output, re.IGNORECASE | re.MULTILINE)
    if not match:
        return None
    return match.group(1).lower()


def parse_linux_iw_survey_noise(output: str) -> int | None:
    """Linux `iw dev <iface> survey dump`에서 `[in use]` 채널의 잡음(dBm)을 읽는다.

    형식 근거: iw 소스 survey.c (`frequency:\t\t\t%u MHz [in use]`, `noise:\t\t\t\t%d dBm`).
    0, -256 같은 잘못된 값은 버린다.
    """
    in_use = False
    for line in output.splitlines():
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("survey data from "):
            in_use = False
            continue
        if lower.startswith("frequency:"):
            in_use = "[in use]" in lower
            continue
        if in_use and lower.startswith("noise:"):
            match = re.search(r"noise:\s*(-?\d+)\s*dBm\b", stripped, re.IGNORECASE)
            if match:
                return _validate_noise_dbm(int(match.group(1)))
            return None
    return None


def parse_linux_iw_associated_bss_load(
    output: str,
    *,
    max_age_sec: float = MAX_SCAN_AGE_SEC,
    boottime_sec: float | None = None,
) -> tuple[float | None, int | None]:
    """Linux `iw dev <iface> scan dump`에서 `-- associated` 블록의 BSS Load만 읽는다.

    형식 근거: iw 소스 scan.c (`print_bss_load`: `* station count: %d`,
    `* channel utilisation: %d/255`, `last seen: %d ms ago` 또는 `[boottime]`).
    다른 AP 블록의 SSID·BSSID·BSS Load는 읽지도 저장하지도 않는다.
    """
    in_assoc = False
    in_bss_load = False
    seen_ms_ago: int | None = None
    seen_boottime_s: float | None = None
    station_count: int | None = None
    channel_util_pct: float | None = None

    for line in output.splitlines():
        if line.startswith("BSS "):
            if in_assoc:
                break
            if "-- associated" in line:
                in_assoc = True
                in_bss_load = False
                bt_match = re.search(
                    r"last seen:\s*(\d+(?:\.\d+)?)s\s+\[boottime\]",
                    line,
                    re.IGNORECASE,
                )
                if bt_match:
                    seen_boottime_s = float(bt_match.group(1))
            continue

        if not in_assoc:
            continue

        stripped = line.strip()
        if not stripped:
            continue

        ms_match = re.match(r"^last seen:\s*(\d+)\s*ms\s+ago\b", stripped, re.IGNORECASE)
        if ms_match:
            seen_ms_ago = int(ms_match.group(1))
            in_bss_load = False
            continue

        bt_match = re.match(
            r"^last seen:\s*(\d+(?:\.\d+)?)s\s+\[boottime\]",
            stripped,
            re.IGNORECASE,
        )
        if bt_match:
            seen_boottime_s = float(bt_match.group(1))
            in_bss_load = False
            continue

        if stripped.lower() == "bss load:":
            in_bss_load = True
            continue

        if in_bss_load:
            if not stripped.startswith("*"):
                in_bss_load = False
                continue
            sta_match = re.match(r"^\*\s*station\s+count:\s*(\d+)\s*$", stripped, re.IGNORECASE)
            if sta_match:
                candidate = int(sta_match.group(1))
                if 0 <= candidate <= 65535:
                    station_count = candidate
                continue
            util_match = re.match(
                r"^\*\s*channel\s+utilisation:\s*(\d+)/255\s*$",
                stripped,
                re.IGNORECASE,
            )
            if util_match:
                raw_util = int(util_match.group(1))
                if 0 <= raw_util <= 255:
                    channel_util_pct = round((raw_util / 255.0) * 100.0, 2)
                continue

    if not in_assoc:
        return None, None

    age_sec: float | None = None
    if seen_ms_ago is not None:
        age_sec = seen_ms_ago / 1000.0
    elif seen_boottime_s is not None and boottime_sec is not None:
        age_sec = boottime_sec - seen_boottime_s

    if age_sec is None or age_sec < 0 or age_sec > max_age_sec:
        return None, None

    return channel_util_pct, station_count


def count_linux_iw_scan_aps(output: str) -> int | None:
    """Linux `iw dev <iface> scan [dump]` 출력에서 주변 AP 개수만 센다.

    SSID 이름과 MAC 주소는 절대 저장하거나 돌려주지 않는다.
    """
    if not output.strip():
        return None
    count = 0
    for line in output.splitlines():
        if line.startswith("BSS "):
            count += 1
    return count if count > 0 else None


def count_linux_nmcli_aps(output: str) -> int | None:
    """Linux `nmcli -t -f BSSID dev wifi list` 출력에서 AP 줄 개수만 센다."""
    lines = [
        line.strip()
        for line in output.splitlines()
        if line.strip() and ":" in line
    ]
    return len(lines) if lines else None


def parse_linux_proc_wireless_rssi(content: str, iface: str | None = None) -> int | None:
    """Linux `/proc/net/wireless`에서 신호 세기(dBm)를 예비로 읽는다."""
    for line in content.splitlines()[2:]:
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        if iface and name.strip() != iface:
            continue
        cols = rest.split()
        if len(cols) >= 3:
            try:
                level = int(float(cols[2].rstrip(".")))
                if -120 <= level <= 0:
                    return level
            except ValueError:
                continue
    return None


def parse_macos_wdutil_info(output: str) -> tuple[int | None, int | None, str | None]:
    """macOS `wdutil info` 출력에서 RSSI, 채널, BSSID 해시를 뽑는다.

    SSID는 읽지 않고 버린다.
    """
    rssi_dbm: int | None = None
    channel: int | None = None
    bssid_hashed: str | None = None

    in_wifi_section = False
    for line in output.splitlines():
        stripped = line.strip()
        if stripped == "WIFI":
            in_wifi_section = True
            continue
        if in_wifi_section and stripped in {"BLUETOOTH", "AWDL", "NETWORK", "DNS"}:
            break
        if not in_wifi_section and ":" not in stripped:
            continue

        if re.match(r"^RSSI\s*:", stripped):
            match = re.search(r"(-?\d+)\s*dBm", stripped)
            if match:
                rssi_dbm = int(match.group(1))
        elif re.match(r"^Channel\s*:", stripped):
            # 예: "Channel : 5g36/80" 또는 "Channel : 36 (5GHz, 80MHz)"
            match = re.search(r"(?:2g|5g|6g)(\d+)", stripped, re.IGNORECASE)
            if not match:
                match = re.search(r"Channel\s*:\s*(\d+)", stripped)
            if match:
                channel = int(match.group(1))
        elif re.match(r"^BSSID\s*:", stripped):
            raw = stripped.split(":", 1)[1].strip()
            bssid_hashed = hash_bssid(raw)

    return rssi_dbm, channel, bssid_hashed


def parse_macos_system_profiler(output: str) -> WifiInfo:
    """macOS `system_profiler SPAirPortDataType` 출력에서 신호·잡음·채널·주변 AP 개수를 뽑는다.

    주변 네트워크 이름은 저장하지 않고 항목 개수만 센다.
    채널 사용률, 접속 기기 수, 절전 상태는 비권한 기본 출력에 없으므로 빈칸으로 둔다.
    """
    rssi_dbm: int | None = None
    noise_dbm: int | None = None
    channel: int | None = None
    bssid_hashed: str | None = None
    nearby_count: int | None = None

    in_current = False
    in_other = False
    other_indent: int | None = None
    other_aps = 0

    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        indent = len(line) - len(line.lstrip(" "))

        if stripped == "Current Network Information:":
            in_current = True
            in_other = False
            continue
        if stripped == "Other Local Wi-Fi Networks:":
            in_current = False
            in_other = True
            other_indent = None
            continue

        if in_current:
            if stripped.startswith("Signal / Noise:"):
                match = re.search(
                    r"Signal\s*/\s*Noise:\s*(-?\d+)\s*dBm(?:\s*/\s*(-?\d+)\s*dBm)?",
                    stripped,
                    re.IGNORECASE,
                )
                if match:
                    rssi_dbm = int(match.group(1))
                    if match.group(2) is not None:
                        noise_dbm = _validate_noise_dbm(int(match.group(2)))
            elif stripped.startswith("Channel:"):
                match = re.search(r"Channel:\s*(\d+)", stripped)
                if match:
                    channel = int(match.group(1))
            elif stripped.startswith("BSSID:"):
                raw = stripped.split(":", 1)[1].strip()
                bssid_hashed = hash_bssid(raw)
        elif in_other:
            # Other Local Wi-Fi Networks 아래에서 같은 들여쓰기의 "<네트워크이름>:" 줄만 센다.
            if stripped.endswith(":"):
                if other_indent is None:
                    other_indent = indent
                if indent == other_indent:
                    other_aps += 1
                elif indent < other_indent:
                    in_other = False

    if other_aps > 0:
        # 현재 연결 AP까지 포함해 주변 감지 개수로 집계하거나, 다른 네트워크 수를 그대로 기록한다.
        nearby_count = other_aps

    return WifiInfo(
        rssi_dbm=rssi_dbm,
        wifi_channel=channel,
        bssid_hash=bssid_hashed,
        nearby_ap_count=nearby_count,
        noise_dbm=noise_dbm,
        snr_db=_compute_snr_db(rssi_dbm, noise_dbm),
    )


def parse_macos_airport_info(output: str) -> tuple[int | None, int | None, str | None]:
    """구버전 macOS `airport -I` 출력에서 RSSI, 채널, BSSID 해시를 뽑는다."""
    rssi_dbm: int | None = None
    channel: int | None = None
    bssid_hashed: str | None = None

    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("agrCtlRSSI:"):
            try:
                rssi_dbm = int(stripped.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif stripped.startswith("channel:"):
            match = re.search(r"channel:\s*(\d+)", stripped)
            if match:
                channel = int(match.group(1))
        elif stripped.startswith("BSSID:"):
            raw = stripped.split(":", 1)[1].strip()
            bssid_hashed = hash_bssid(raw)

    return rssi_dbm, channel, bssid_hashed


def count_macos_airport_scan(output: str) -> int | None:
    """구버전 macOS `airport -s` 출력에서 헤더를 뺀 주변 AP 줄 개수만 센다."""
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) <= 1:
        return None
    count = sum(1 for line in lines[1:] if _MAC_RE.search(line))
    return count if count > 0 else None


def _detect_linux_wifi_iface(
    default_iface: str | None,
    run_cmd: CommandRunner,
) -> str | None:
    """Linux에서 무선 인터페이스 이름을 찾는다."""
    try:
        proc = run_cmd(["iw", "dev"], 5.0)
        if proc.returncode == 0:
            interfaces = re.findall(r"^\s*Interface\s+(\S+)", proc.stdout, re.MULTILINE)
            if default_iface and default_iface in interfaces:
                return default_iface
            if interfaces:
                return interfaces[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return default_iface


def collect_wifi_info(
    iface: str | None = None,
    os_name: str | None = None,
    run_cmd: CommandRunner = _default_run_cmd,
    proc_wireless_path: Path = Path("/proc/net/wireless"),
) -> WifiInfo:
    """가능한 무선 정보만 수집한다. 권한이 없거나 유선이면 빈 값으로 둔다."""
    system = (os_name or platform.system()).lower()

    if system == "linux":
        wifi_iface = _detect_linux_wifi_iface(iface, run_cmd)
        rssi_dbm: int | None = None
        channel: int | None = None
        bssid_hashed: str | None = None
        nearby_count: int | None = None
        noise_dbm: int | None = None
        channel_util_pct: float | None = None
        ap_station_count: int | None = None
        power_save: str | None = None

        if wifi_iface:
            try:
                proc = run_cmd(["iw", "dev", wifi_iface, "link"], 5.0)
                if proc.returncode == 0:
                    rssi_dbm, channel, bssid_hashed = parse_linux_iw_link(proc.stdout)
            except (OSError, subprocess.SubprocessError):
                pass

            if rssi_dbm is None and proc_wireless_path.exists():
                try:
                    content = proc_wireless_path.read_text(encoding="utf-8", errors="replace")
                    rssi_dbm = parse_linux_proc_wireless_rssi(content, iface=wifi_iface)
                except OSError:
                    pass

            # 절전 상태는 읽기만 하며 프로그램이 바꾸지 않는다.
            try:
                proc = run_cmd(["iw", "dev", wifi_iface, "get", "power_save"], 5.0)
                if proc.returncode == 0:
                    power_save = parse_linux_iw_power_save(proc.stdout)
            except (OSError, subprocess.SubprocessError):
                pass

            # 현재 사용 중인([in use]) 채널의 잡음만 읽는다.
            try:
                proc = run_cmd(["iw", "dev", wifi_iface, "survey", "dump"], 5.0)
                if proc.returncode == 0:
                    noise_dbm = parse_linux_iw_survey_noise(proc.stdout)
            except (OSError, subprocess.SubprocessError):
                pass

            # 주변 AP 개수: SSID를 아예 요청하지 않고 BSSID 줄 수만 센다.
            # nmcli는 마지막 스캔이 30초를 넘으면 새로 스캔한다. 측정 간격이 길어도 아래 scan dump가
            # 오래된 값이 되지 않도록 먼저 실행한다. ping은 이미 끝난 뒤다.
            try:
                proc = run_cmd(["nmcli", "-t", "-f", "BSSID", "dev", "wifi", "list"], 8.0)
                if proc.returncode == 0:
                    nearby_count = count_linux_nmcli_aps(proc.stdout)
            except (OSError, subprocess.SubprocessError):
                pass

            # BSS Load는 저장된 scan dump에서 -- associated 블록만 메모리에서 읽는다.
            # 새 active scan은 채널을 옮겨 다녀 ping에 영향을 줄 수 있으므로 BSS Load용으로 강제하지 않는다.
            scan_dump_stdout = ""
            try:
                proc = run_cmd(["iw", "dev", wifi_iface, "scan", "dump"], 8.0)
                if proc.returncode == 0:
                    scan_dump_stdout = proc.stdout
                    channel_util_pct, ap_station_count = parse_linux_iw_associated_bss_load(
                        scan_dump_stdout,
                        boottime_sec=_current_boottime_sec(),
                    )
            except (OSError, subprocess.SubprocessError):
                pass

            if nearby_count is None and scan_dump_stdout:
                nearby_count = count_linux_iw_scan_aps(scan_dump_stdout)

            # ping이 모두 끝난 뒤에만 예비로 새 스캔을 시도하며, 권한이 없으면 조용히 빈칸으로 둔다.
            if nearby_count is None:
                try:
                    proc = run_cmd(["iw", "dev", wifi_iface, "scan"], 8.0)
                    if proc.returncode == 0:
                        nearby_count = count_linux_iw_scan_aps(proc.stdout)
                except (OSError, subprocess.SubprocessError):
                    pass

        return WifiInfo(
            rssi_dbm=rssi_dbm,
            wifi_channel=channel,
            bssid_hash=bssid_hashed,
            nearby_ap_count=nearby_count,
            noise_dbm=noise_dbm,
            snr_db=_compute_snr_db(rssi_dbm, noise_dbm),
            channel_util_pct=channel_util_pct,
            ap_station_count=ap_station_count,
            wifi_power_save=power_save,
        )

    if system == "darwin":
        rssi_dbm = None
        noise_dbm = None
        channel = None
        bssid_hashed = None
        nearby_count = None

        # 1) 권한 없이도 동작하는 system_profiler를 먼저 시도한다.
        try:
            proc = run_cmd(["system_profiler", "SPAirPortDataType"], 10.0)
            if proc.returncode == 0:
                info = parse_macos_system_profiler(proc.stdout)
                rssi_dbm = info.rssi_dbm
                noise_dbm = info.noise_dbm
                channel = info.wifi_channel
                bssid_hashed = info.bssid_hash
                nearby_count = info.nearby_ap_count
        except (OSError, subprocess.SubprocessError):
            pass

        # 2) 빠진 항목이 있으면 wdutil info를 시도한다(권한 없으면 조용히 건너뜀).
        if rssi_dbm is None or channel is None or bssid_hashed is None:
            try:
                proc = run_cmd(["wdutil", "info"], 5.0)
                if proc.returncode == 0:
                    w_rssi, w_ch, w_bssid = parse_macos_wdutil_info(proc.stdout)
                    rssi_dbm = rssi_dbm if rssi_dbm is not None else w_rssi
                    channel = channel if channel is not None else w_ch
                    bssid_hashed = bssid_hashed or w_bssid
            except (OSError, subprocess.SubprocessError):
                pass

        # 3) 구버전 macOS에 airport 도구가 남아 있으면 예비로 쓴다.
        airport_bin = (
            "/System/Library/PrivateFrameworks/Apple80211.framework/"
            "Versions/Current/Resources/airport"
        )
        if os.path.exists(airport_bin):
            if rssi_dbm is None or channel is None or bssid_hashed is None:
                try:
                    proc = run_cmd([airport_bin, "-I"], 5.0)
                    if proc.returncode == 0:
                        a_rssi, a_ch, a_bssid = parse_macos_airport_info(proc.stdout)
                        rssi_dbm = rssi_dbm if rssi_dbm is not None else a_rssi
                        channel = channel if channel is not None else a_ch
                        bssid_hashed = bssid_hashed or a_bssid
                except (OSError, subprocess.SubprocessError):
                    pass
            if nearby_count is None:
                try:
                    proc = run_cmd([airport_bin, "-s"], 8.0)
                    if proc.returncode == 0:
                        nearby_count = count_macos_airport_scan(proc.stdout)
                except (OSError, subprocess.SubprocessError):
                    pass

        return WifiInfo(
            rssi_dbm=rssi_dbm,
            wifi_channel=channel,
            bssid_hash=bssid_hashed,
            nearby_ap_count=nearby_count,
            noise_dbm=noise_dbm,
            snr_db=_compute_snr_db(rssi_dbm, noise_dbm),
        )

    return WifiInfo()


def validate_speed_options(
    speed_test: bool,
    speed_url: str | None,
    speed_max_bytes: int,
    speed_min_interval: float,
) -> None:
    """속도 측정 옵션이 안전한 범위 안에 있는지 검사한다."""
    if not speed_test:
        return
    if not speed_url:
        raise ValueError("속도 측정을 켜려면 --speed-url로 대상 URL을 직접 지정해야 한다.")
    parsed = urllib.parse.urlparse(speed_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("--speed-url은 http:// 또는 https:// 주소여야 한다.")
    if speed_max_bytes <= 0 or speed_max_bytes > HARD_SPEED_MAX_BYTES:
        raise ValueError(
            f"--speed-max-bytes는 1 이상 {HARD_SPEED_MAX_BYTES} 이하(최대 5 MiB)여야 한다."
        )
    if speed_min_interval < MIN_SPEED_INTERVAL_SEC:
        raise ValueError(
            f"--speed-min-interval은 최소 {int(MIN_SPEED_INTERVAL_SEC)}초 이상이어야 한다."
        )


def find_last_speed_test_timestamp(csv_path: Path) -> datetime | None:
    """CSV에서 마지막으로 속도 측정을 시도한(성공·실패 모두 포함) 시각을 찾는다.

    systemd timer처럼 스크립트를 여러 번 따로 실행해도 실패 시도를 포함해
    최소 간격을 지키기 위해 확인한다.
    """
    if not csv_path.exists():
        return None
    last_ts: datetime | None = None
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                attempted = (row.get("speed_test_status") or "").strip()
                has_value = (row.get("download_mbps") or "").strip()
                if attempted or has_value:
                    raw_ts = (row.get("timestamp") or "").strip()
                    if raw_ts:
                        try:
                            last_ts = datetime.fromisoformat(raw_ts)
                        except ValueError:
                            continue
    except OSError:
        return None
    return last_ts


def measure_download_mbps(
    url: str,
    max_bytes: int = DEFAULT_SPEED_MAX_BYTES,
    timeout_sec: float = DEFAULT_SPEED_TIMEOUT_SEC,
    opener: urllib.request.OpenerDirector | None = None,
) -> float | None:
    """지정된 URL에서 작은 크기(최대 max_bytes)만 받아 다운로드 속도(Mbps)를 잰다."""
    capped_bytes = min(max(1, max_bytes), HARD_SPEED_MAX_BYTES)
    active_opener = opener or urllib.request.build_opener()
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "netauto-lab-probe/1.0",
            "Range": f"bytes=0-{capped_bytes - 1}",
        },
        method="GET",
    )
    chunk_size = 64 * 1024
    total_read = 0
    start = time.perf_counter()
    try:
        with active_opener.open(request, timeout=timeout_sec) as response:
            while total_read < capped_bytes:
                to_read = min(chunk_size, capped_bytes - total_read)
                chunk = response.read(to_read)
                if not chunk:
                    break
                total_read += len(chunk)
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        return None

    elapsed = time.perf_counter() - start
    if total_read <= 0 or elapsed <= 0:
        return None
    mbps = (total_read * 8.0) / (elapsed * 1_000_000.0)
    return round(mbps, 3)


def _fmt(value: Any) -> str:
    """CSV에 기록할 값으로 바꾼다. None은 빈칸으로 둔다."""
    if value is None:
        return ""
    return str(value)


def measure_once(
    *,
    period: str = "",
    seat: str = "",
    gateway_override: str | None = None,
    external_host: str = DEFAULT_EXTERNAL_HOST,
    dns_host: str = DEFAULT_DNS_HOST,
    portal_url: str = DEFAULT_PORTAL_URL,
    ping_count: int = DEFAULT_PING_COUNT,
    ping_timeout_sec: float = DEFAULT_PING_TIMEOUT_SEC,
    speed_test: bool = False,
    speed_url: str | None = None,
    speed_max_bytes: int = DEFAULT_SPEED_MAX_BYTES,
    speed_min_interval: float = MIN_SPEED_INTERVAL_SEC,
    last_speed_test_at: datetime | None = None,
    now: datetime | None = None,
    os_name: str | None = None,
    run_cmd: CommandRunner = _default_run_cmd,
    dns_resolver: Callable[[str, None], Any] = socket.getaddrinfo,
    portal_opener: urllib.request.OpenerDirector | None = None,
    speed_opener: urllib.request.OpenerDirector | None = None,
    proc_route_path: Path = Path("/proc/net/route"),
    proc_wireless_path: Path = Path("/proc/net/wireless"),
) -> tuple[dict[str, str], datetime | None]:
    """측정을 1회 수행하고 CSV 행 사전과 갱신된 마지막 속도 측정 시각을 돌려준다."""
    validate_speed_options(speed_test, speed_url, speed_max_bytes, speed_min_interval)

    current_time = now or datetime.now().astimezone()
    system = (os_name or platform.system()).lower()

    detected_gw, detected_iface = detect_default_gateway(
        os_name=system,
        run_cmd=run_cmd,
        proc_route_path=proc_route_path,
    )
    gateway_ip = gateway_override or detected_gw

    gw_stats, ext_stats = run_parallel_pings(
        gateway_ip=gateway_ip,
        external_host=external_host,
        count=ping_count,
        timeout_sec=ping_timeout_sec,
        os_name=system,
        run_cmd=run_cmd,
    )
    dns_ms = measure_dns_ms(host=dns_host, resolver=dns_resolver)
    portal_status, portal_http_status = check_portal_status(
        url=portal_url,
        opener=portal_opener,
    )
    wifi = collect_wifi_info(
        iface=detected_iface,
        os_name=system,
        run_cmd=run_cmd,
        proc_wireless_path=proc_wireless_path,
    )

    download_mbps: float | None = None
    speed_test_status = ""
    updated_speed_at = last_speed_test_at
    if speed_test and speed_url and portal_status == "logged_in":
        can_run_speed = True
        if last_speed_test_at is not None:
            prev_ts = last_speed_test_at
            if prev_ts.tzinfo is None and current_time.tzinfo is not None:
                prev_ts = prev_ts.replace(tzinfo=current_time.tzinfo)
            elif prev_ts.tzinfo is not None and current_time.tzinfo is None:
                prev_ts = prev_ts.replace(tzinfo=None)
            elapsed_since_last = (current_time - prev_ts).total_seconds()
            if elapsed_since_last < speed_min_interval:
                can_run_speed = False
        if can_run_speed:
            download_mbps = measure_download_mbps(
                url=speed_url,
                max_bytes=speed_max_bytes,
                opener=speed_opener,
            )
            # 실패한 시도도 최소 간격에 포함해 바로 재시도하며 망에 부담을 주지 않게 한다.
            updated_speed_at = current_time
            speed_test_status = "ok" if download_mbps is not None else "failed"

    row = {
        "timestamp": current_time.isoformat(timespec="seconds"),
        "period": period,
        "seat": seat,
        "os": system,
        "gateway_ip": _fmt(gateway_ip),
        "external_host": external_host,
        "gw_ping_avg_ms": _fmt(gw_stats.avg_ms),
        "gw_ping_median_ms": _fmt(gw_stats.median_ms),
        "gw_ping_p95_ms": _fmt(gw_stats.p95_ms),
        "gw_ping_max_ms": _fmt(gw_stats.max_ms),
        "gw_ping_loss_pct": _fmt(gw_stats.loss_pct),
        "ext_ping_avg_ms": _fmt(ext_stats.avg_ms),
        "ext_ping_median_ms": _fmt(ext_stats.median_ms),
        "ext_ping_p95_ms": _fmt(ext_stats.p95_ms),
        "ext_ping_max_ms": _fmt(ext_stats.max_ms),
        "ext_ping_loss_pct": _fmt(ext_stats.loss_pct),
        "dns_ms": _fmt(dns_ms),
        "portal_status": portal_status,
        "portal_http_status": _fmt(portal_http_status),
        "rssi_dbm": _fmt(wifi.rssi_dbm),
        "wifi_channel": _fmt(wifi.wifi_channel),
        "bssid_hash": _fmt(wifi.bssid_hash),
        "nearby_ap_count": _fmt(wifi.nearby_ap_count),
        "download_mbps": _fmt(download_mbps),
        "speed_test_status": speed_test_status,
        "noise_dbm": _fmt(wifi.noise_dbm),
        "snr_db": _fmt(wifi.snr_db),
        "channel_util_pct": _fmt(wifi.channel_util_pct),
        "ap_station_count": _fmt(wifi.ap_station_count),
        "wifi_power_save": _fmt(wifi.wifi_power_save),
    }
    return row, updated_speed_at


def _read_csv_header(csv_path: Path) -> list[str] | None:
    """기존 CSV의 머리글을 읽는다. 파일이 없거나 비어 있으면 None을 돌려준다."""
    if not csv_path.exists() or csv_path.stat().st_size == 0:
        return None
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        return next(reader, None)


def validate_csv_header(csv_path: Path) -> str:
    """기존 CSV 머리글이 새 열 목록과 호환되는지 검사한다.

    - "new": 파일이 없거나 비어 있음
    - "current": 현재 열 목록과 정확히 같음
    - "upgrade": 현재 열 목록의 부분집합(옛 형식)이라 확장 가능

    알 수 없는 열이나 중복 열이 있으면 원본을 건드리지 않고 ValueError를 올린다.
    """
    header = _read_csv_header(csv_path)
    if header is None:
        return "new"
    if not header or any(not col.strip() for col in header):
        raise ValueError(f"CSV 머리글이 비어 있거나 잘못되었다: {csv_path}")
    if len(set(header)) != len(header):
        raise ValueError(f"CSV 머리글에 중복된 열 이름이 있다: {csv_path}")
    if header == CSV_COLUMNS:
        return "current"
    unknown = [col for col in header if col not in CSV_COLUMNS]
    if unknown:
        raise ValueError(
            f"알 수 없는 CSV 머리글이라 데이터를 건드리지 않고 종료한다: {csv_path} "
            f"(알 수 없는 열: {', '.join(unknown)})"
        )
    return "upgrade"


def upgrade_csv_header(csv_path: Path) -> Path:
    """옛 CSV의 `.bak` 사본을 남기고 임시 파일 + os.replace로 새 머리글로 바꾼다."""
    bak_path = csv_path.with_name(csv_path.name + ".bak")
    shutil.copy2(csv_path, bak_path)

    tmp_path: Path | None = None
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as src:
            reader = csv.DictReader(src)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=csv_path.parent,
                prefix=csv_path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                writer = csv.DictWriter(tmp, fieldnames=CSV_COLUMNS, lineterminator="\n")
                writer.writeheader()
                for old_row in reader:
                    writer.writerow({col: old_row.get(col, "") for col in CSV_COLUMNS})
                tmp.flush()
                os.fsync(tmp.fileno())
        # 임시 파일은 만든 사람만 읽을 수 있으므로 원래 파일의 권한을 되돌린다.
        shutil.copymode(csv_path, tmp_path)
        os.replace(tmp_path, csv_path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return bak_path


def append_csv_row(csv_path: Path, row: dict[str, str]) -> None:
    """CSV 파일에 한 줄을 추가한다.

    파일이 없거나 비어 있으면 헤더를 먼저 쓰고, 옛 부분집합 헤더면 `.bak` 사본을 남긴 뒤
    임시 파일 + os.replace로 안전하게 새 헤더로 바꾼다.
    """
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    schema_state = validate_csv_header(csv_path)
    if schema_state == "upgrade":
        upgrade_csv_header(csv_path)
    write_header = schema_state == "new"
    with csv_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, lineterminator="\n")
        if write_header:
            writer.writeheader()
        writer.writerow({col: row.get(col, "") for col in CSV_COLUMNS})
        handle.flush()


def format_summary_line(row: dict[str, str]) -> str:
    """터미널에 보여 줄 한 줄 요약을 만든다(SSID나 원본 MAC은 포함하지 않는다)."""
    gw_p95 = row["gw_ping_p95_ms"] or "-"
    gw_loss = row["gw_ping_loss_pct"] or "-"
    ext_p95 = row["ext_ping_p95_ms"] or "-"
    ext_loss = row["ext_ping_loss_pct"] or "-"
    dns = row["dns_ms"] or "-"
    portal = row["portal_status"]
    ap_cnt = row["nearby_ap_count"] or "-"
    snr = row.get("snr_db") or "-"
    util = row.get("channel_util_pct") or "-"
    sta = row.get("ap_station_count") or "-"
    ps = row.get("wifi_power_save") or "-"
    return (
        f"[{row['timestamp']}] period={row['period'] or '-'} seat={row['seat'] or '-'} "
        f"gw={row['gateway_ip'] or '-'}(p95={gw_p95}ms,loss={gw_loss}%) "
        f"ext={row['external_host']}(p95={ext_p95}ms,loss={ext_loss}%) "
        f"dns={dns}ms portal={portal} nearby_aps={ap_cnt} "
        f"snr={snr}dB util={util}% sta={sta} ps={ps}"
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """명령줄 인자 파서를 만든다."""
    parser = argparse.ArgumentParser(
        description="도서관 와이파이 구간별 측정 스크립트 (표준 라이브러리 전용)"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"결과를 추가할 CSV 파일 경로 (기본값: {DEFAULT_OUTPUT_PATH})",
    )
    parser.add_argument(
        "--period",
        choices=VALID_PERIODS,
        default="",
        help="측정 시기 라벨 (vacation / semester / exam)",
    )
    parser.add_argument(
        "--seat",
        default="",
        help="측정 자리 라벨 (예: seat-a, 개인정보는 넣지 않는다)",
    )
    parser.add_argument(
        "--gateway",
        default=None,
        help="기본 게이트웨이 IP를 직접 지정할 때만 사용 (생략하면 자동 탐지)",
    )
    parser.add_argument(
        "--external-host",
        default=DEFAULT_EXTERNAL_HOST,
        help=f"외부 ping 대상 (기본값: {DEFAULT_EXTERNAL_HOST})",
    )
    parser.add_argument(
        "--dns-host",
        default=DEFAULT_DNS_HOST,
        help=f"DNS 조회 시간을 잴 도메인 (기본값: {DEFAULT_DNS_HOST})",
    )
    parser.add_argument(
        "--portal-url",
        default=DEFAULT_PORTAL_URL,
        help=f"캡티브 포털 확인 URL (기본값: {DEFAULT_PORTAL_URL})",
    )
    parser.add_argument(
        "--ping-count",
        type=int,
        default=DEFAULT_PING_COUNT,
        help=f"대상당 ping 횟수 (기본값: {DEFAULT_PING_COUNT})",
    )
    parser.add_argument(
        "--ping-timeout",
        type=float,
        default=DEFAULT_PING_TIMEOUT_SEC,
        help=f"ping 1회 응답 제한 시간(초) (기본값: {DEFAULT_PING_TIMEOUT_SEC})",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help=(
            f"반복 측정 간격(초, 최소 {int(MIN_INTERVAL_SEC)}초). "
            "지정하지 않으면 1회만 측정하고 종료한다"
        ),
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="--interval과 함께 쓸 때 최대 측정 횟수 (생략하면 Ctrl+C까지 반복)",
    )
    parser.add_argument(
        "--speed-test",
        action="store_true",
        default=False,
        help="작은 크기 다운로드 속도 측정을 켠다 (기본값: 꺼짐)",
    )
    parser.add_argument(
        "--speed-url",
        default=None,
        help="속도 측정 대상 URL (--speed-test 사용 시 반드시 지정)",
    )
    parser.add_argument(
        "--speed-max-bytes",
        type=int,
        default=DEFAULT_SPEED_MAX_BYTES,
        help=f"속도 측정 최대 다운로드 크기(바이트, 기본 {DEFAULT_SPEED_MAX_BYTES}, 상한 {HARD_SPEED_MAX_BYTES})",
    )
    parser.add_argument(
        "--speed-min-interval",
        type=float,
        default=MIN_SPEED_INTERVAL_SEC,
        help=f"속도 측정 최소 간격(초, 최소 {int(MIN_SPEED_INTERVAL_SEC)}초)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 진입점."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    current_os = platform.system()
    if current_os.lower() not in SUPPORTED_OSES:
        print(
            f"지원하지 않는 운영체제다: {current_os}. "
            "measure.py는 macOS(darwin)와 Linux에서만 실행한다.",
            file=sys.stderr,
        )
        return 2

    if args.ping_count < 1:
        parser.error("--ping-count는 1 이상이어야 한다.")
    if args.ping_timeout <= 0:
        parser.error("--ping-timeout은 0보다 커야 한다.")
    if args.interval is not None and args.interval < MIN_INTERVAL_SEC:
        parser.error(f"--interval은 최소 {int(MIN_INTERVAL_SEC)}초 이상이어야 한다.")
    if args.count is not None and args.count < 1:
        parser.error("--count는 1 이상이어야 한다.")

    try:
        validate_speed_options(
            speed_test=args.speed_test,
            speed_url=args.speed_url,
            speed_max_bytes=args.speed_max_bytes,
            speed_min_interval=args.speed_min_interval,
        )
    except ValueError as err:
        parser.error(str(err))

    # 측정 전에 기존 CSV 머리글을 먼저 검사해 알 수 없는 형식이면 데이터를 건드리지 않는다.
    try:
        validate_csv_header(args.output)
    except ValueError as err:
        print(str(err), file=sys.stderr)
        return 1

    last_speed_at = find_last_speed_test_timestamp(args.output) if args.speed_test else None
    runs_done = 0
    max_runs = 1 if args.interval is None else args.count
    warned_power_save = False

    try:
        while True:
            started = time.monotonic()
            row, last_speed_at = measure_once(
                period=args.period,
                seat=args.seat,
                gateway_override=args.gateway,
                external_host=args.external_host,
                dns_host=args.dns_host,
                portal_url=args.portal_url,
                ping_count=args.ping_count,
                ping_timeout_sec=args.ping_timeout,
                speed_test=args.speed_test,
                speed_url=args.speed_url,
                speed_max_bytes=args.speed_max_bytes,
                speed_min_interval=args.speed_min_interval,
                last_speed_test_at=last_speed_at,
            )
            append_csv_row(args.output, row)
            print(format_summary_line(row), flush=True)
            if not warned_power_save and row.get("wifi_power_save") == "on":
                print(
                    "안내: 와이파이 절전(wifi_power_save)이 켜져(on) 있어 ping이 실제보다 느리게 보일 수 있다. "
                    "라즈베리 파이에서 끄는 방법은 probe/README.md를 참고한다.",
                    flush=True,
                )
                warned_power_save = True
            runs_done += 1

            if max_runs is not None and runs_done >= max_runs:
                break
            if args.interval is None:
                break

            remaining = args.interval - (time.monotonic() - started)
            if remaining > 0:
                time.sleep(remaining)
    except KeyboardInterrupt:
        print("\n측정을 중단했다.", file=sys.stderr)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
