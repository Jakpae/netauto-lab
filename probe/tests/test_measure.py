"""probe/measure.py 단위 시험. 실제 네트워크나 무선 장치 없이 돈다."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import subprocess
import sys
import urllib.error

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from probe import measure


# --- 실제 형식 예시 출력 (가상 주소 사용) ---

LINUX_IP_ROUTE_OUTPUT = """\
default via 192.0.2.1 dev wlan0 proto dhcp src 192.0.2.42 metric 600
"""

LINUX_PROC_ROUTE_CONTENT = """\
Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT
eth0\t00000000\t010200C0\t0003\t0\t0\t100\t00000000\t0\t0\t0
eth0\t000200C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0
"""

MACOS_ROUTE_OUTPUT = """\
   route to: default
destination: default
       mask: default
    gateway: 192.0.2.1
  interface: en0
      flags: <UP,GATEWAY,DONE,STATIC,PRCLONING,GLOBAL>
 recvpipe  sendpipe  ssthresh  rtt,msec    rttvar  hopcount      mtu     expire
       0         0         0         0         0         0      1500         0
"""

MACOS_PING_OK = """\
PING 192.0.2.1 (192.0.2.1): 56 data bytes
64 bytes from 192.0.2.1: icmp_seq=0 ttl=64 time=3.214 ms
64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=4.102 ms
64 bytes from 192.0.2.1: icmp_seq=2 ttl=64 time=2.987 ms
64 bytes from 192.0.2.1: icmp_seq=3 ttl=64 time=5.410 ms
64 bytes from 192.0.2.1: icmp_seq=4 ttl=64 time=3.788 ms

--- 192.0.2.1 ping statistics ---
5 packets transmitted, 5 packets received, 0.0% packet loss
round-trip min/avg/max/stddev = 2.987/3.900/5.410/0.854 ms
"""

LINUX_IPUTILS_PING_OK = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.
64 bytes from 8.8.8.8: icmp_seq=1 ttl=115 time=15.2 ms
64 bytes from 8.8.8.8: icmp_seq=2 ttl=115 time=16.8 ms
64 bytes from 8.8.8.8: icmp_seq=3 ttl=115 time=14.9 ms
64 bytes from 8.8.8.8: icmp_seq=4 ttl=115 time=22.4 ms

--- 8.8.8.8 ping statistics ---
5 packets transmitted, 4 received, 20% packet loss, time 4006ms
rtt min/avg/max/mdev = 14.900/17.325/22.400/2.990 ms
"""

LINUX_BUSYBOX_PING_OK = """\
PING 10.0.12.2 (10.0.12.2): 56 data bytes
64 bytes from 10.0.12.2: seq=0 ttl=64 time=0.214 ms
64 bytes from 10.0.12.2: seq=1 ttl=64 time=0.185 ms
64 bytes from 10.0.12.2: seq=2 ttl=64 time=0.301 ms

--- 10.0.12.2 ping statistics ---
3 packets transmitted, 3 packets received, 0% packet loss
round-trip min/avg/max = 0.185/0.233/0.301 ms
"""

MACOS_PING_LOSS_100 = """\
PING 8.8.8.8 (8.8.8.8): 56 data bytes
Request timeout for icmp_seq 0
Request timeout for icmp_seq 1
Request timeout for icmp_seq 2

--- 8.8.8.8 ping statistics ---
3 packets transmitted, 0 packets received, 100.0% packet loss
"""

LINUX_PING_LOSS_100 = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.
From 192.0.2.1 icmp_seq=1 Destination Net Unreachable

--- 8.8.8.8 ping statistics ---
5 packets transmitted, 0 received, +1 errors, 100% packet loss, time 4082ms
"""

LINUX_IW_LINK_OUTPUT = """\
Connected to 02:aa:bb:cc:dd:ee (on wlan0)
\tSSID: SecretLibraryHotspot
\tfreq: 5180
\tsignal: -57 dBm
\ttx bitrate: 433.3 MBit/s
"""

LINUX_IW_SCAN_OUTPUT = """\
BSS 02:11:22:33:44:55(on wlan0) -- associated
\tfreq: 5180
\tSSID: SecretCampusWifi
BSS 02:66:77:88:99:aa(on wlan0)
\tfreq: 2437
\tSSID: StrangerPhoneHotspot
BSS 02:bb:cc:dd:ee:ff(on wlan0)
\tfreq: 5220
\tSSID: AnotherPersonalHotspot
"""

LINUX_NMCLI_BSSID_OUTPUT = """\
02\\:11\\:22\\:33\\:44\\:55
02\\:66\\:77\\:88\\:99\\:aa
"""

MACOS_SYSTEM_PROFILER_OUTPUT = """\
Wi-Fi:
      Interfaces:
        en0:
          Current Network Information:
            SecretCampusWifi:
              PHY Mode: 802.11ax
              Channel: 36 (5GHz, 80MHz)
              BSSID: 2:aa:bb:cc:dd:ee
              Signal / Noise: -54 dBm / -91 dBm
          Other Local Wi-Fi Networks:
            StrangerPhoneHotspot:
              Channel: 6 (2GHz, 20MHz)
              Signal / Noise: -68 dBm / -90 dBm
            AnotherPersonalHotspot:
              Channel: 149 (5GHz, 80MHz)
              Signal / Noise: -72 dBm / -92 dBm
            <redacted>:
              Channel: 1 (2GHz, 20MHz)
              Signal / Noise: -80 dBm / -90 dBm
"""

MACOS_WDUTIL_OUTPUT = """\
WIFI
    MAC Address          : 02:00:00:00:00:01
    Interface Name       : en0
    SSID                 : SecretCampusWifi
    BSSID                : 02:aa:bb:cc:dd:ee
    RSSI                 : -58 dBm
    Channel              : 5g36/80
BLUETOOTH
    Power                : On
"""


class _FakeResponse:
    def __init__(self, status: int, body: bytes = b"") -> None:
        self.status = status
        self._buf = io.BytesIO(body)

    def getcode(self) -> int:
        return self.status

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _FakeOpener:
    def __init__(self, result: object) -> None:
        self._result = result

    def open(self, request: object, timeout: float = 5.0) -> object:
        if isinstance(self._result, BaseException):
            raise self._result
        return self._result


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["fake"], returncode=returncode, stdout=stdout, stderr=stderr)


def test_parse_default_gateway_linux_ip() -> None:
    gw, iface = measure.parse_default_gateway_linux_ip(LINUX_IP_ROUTE_OUTPUT)
    assert gw == "192.0.2.1"
    assert iface == "wlan0"


def test_parse_default_gateway_proc_route() -> None:
    gw, iface = measure.parse_default_gateway_proc_route(LINUX_PROC_ROUTE_CONTENT)
    assert gw == "192.0.2.1"
    assert iface == "eth0"


def test_parse_default_gateway_macos() -> None:
    gw, iface = measure.parse_default_gateway_macos(MACOS_ROUTE_OUTPUT)
    assert gw == "192.0.2.1"
    assert iface == "en0"


def test_detect_default_gateway_linux_fallback_to_proc_route(tmp_path: Path) -> None:
    proc_route = tmp_path / "route"
    proc_route.write_text(LINUX_PROC_ROUTE_CONTENT, encoding="utf-8")

    def fake_run(cmd: object, timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("ip not installed")

    gw, iface = measure.detect_default_gateway(
        os_name="linux",
        run_cmd=fake_run,
        proc_route_path=proc_route,
    )
    assert gw == "192.0.2.1"
    assert iface == "eth0"


def test_build_ping_command_timeout_units() -> None:
    mac_cmd = measure.build_ping_command("192.0.2.1", count=4, timeout_sec=1.5, os_name="darwin")
    assert mac_cmd == ["ping", "-c", "4", "-W", "1500", "192.0.2.1"]

    linux_cmd = measure.build_ping_command("192.0.2.1", count=4, timeout_sec=2.0, os_name="linux")
    assert linux_cmd == ["ping", "-c", "4", "-W", "2", "192.0.2.1"]


def test_parse_ping_macos_ok() -> None:
    stats = measure.parse_ping_output(MACOS_PING_OK, expected_count=5)
    assert stats.loss_pct == 0.0
    assert stats.max_ms == 5.41
    assert stats.median_ms == 3.788
    assert stats.avg_ms is not None
    assert stats.p95_ms is not None


def test_parse_ping_linux_iputils_partial_loss() -> None:
    stats = measure.parse_ping_output(LINUX_IPUTILS_PING_OK, expected_count=5)
    assert stats.loss_pct == 20.0
    assert stats.max_ms == 22.4
    assert stats.median_ms == pytest.approx(16.0, abs=0.01)


def test_parse_ping_linux_busybox_ok() -> None:
    stats = measure.parse_ping_output(LINUX_BUSYBOX_PING_OK, expected_count=3)
    assert stats.loss_pct == 0.0
    assert stats.max_ms == 0.301
    assert stats.median_ms == 0.214


@pytest.mark.parametrize("output", [MACOS_PING_LOSS_100, LINUX_PING_LOSS_100])
def test_parse_ping_loss_100(output: str) -> None:
    stats = measure.parse_ping_output(output, expected_count=5)
    assert stats.avg_ms is None
    assert stats.median_ms is None
    assert stats.p95_ms is None
    assert stats.max_ms is None
    assert stats.loss_pct == 100.0


def test_portal_status_logged_in() -> None:
    status, code = measure.check_portal_status(opener=_FakeOpener(_FakeResponse(204)))  # type: ignore[arg-type]
    assert status == "logged_in"
    assert code == 204


def test_portal_status_redirect_login_required() -> None:
    err = urllib.error.HTTPError(
        url="http://example.invalid/generate_204",
        code=302,
        msg="Found",
        hdrs=None,  # type: ignore[arg-type]
        fp=None,
    )
    status, code = measure.check_portal_status(opener=_FakeOpener(err))  # type: ignore[arg-type]
    assert status == "login_required"
    assert code == 302


def test_portal_status_http_200_login_required() -> None:
    status, code = measure.check_portal_status(opener=_FakeOpener(_FakeResponse(200, b"<html>login</html>")))  # type: ignore[arg-type]
    assert status == "login_required"
    assert code == 200


def test_portal_status_offline_on_failure() -> None:
    err = urllib.error.URLError("timed out")
    status, code = measure.check_portal_status(opener=_FakeOpener(err))  # type: ignore[arg-type]
    assert status == "offline"
    assert code is None


def test_hash_bssid_normalizes_and_rejects_redacted() -> None:
    h1 = measure.hash_bssid("2:a:bb:cc:dd:ee")
    h2 = measure.hash_bssid("02:0A:BB:CC:DD:EE")
    assert h1 is not None
    assert h1 == h2
    assert len(h1) == 12
    assert measure.hash_bssid("<redacted>") is None
    assert measure.hash_bssid("00:00:00:00:00:00") is None


def test_ssid_and_other_macs_are_not_saved_or_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def fake_run(cmd: list[str] | tuple[str, ...], timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
        joined = " ".join(cmd)
        if joined == "ip route show default":
            return _completed(LINUX_IP_ROUTE_OUTPUT)
        if cmd[0] == "ping":
            return _completed(LINUX_IPUTILS_PING_OK)
        if joined == "iw dev":
            return _completed("phy#0\n\tInterface wlan0\n")
        if joined == "iw dev wlan0 link":
            return _completed(LINUX_IW_LINK_OUTPUT)
        if cmd[0] == "nmcli":
            return _completed(LINUX_NMCLI_BSSID_OUTPUT)
        if joined == "iw dev wlan0 scan dump":
            return _completed(LINUX_IW_SCAN_OUTPUT)
        return _completed(returncode=1)

    row, _ = measure.measure_once(
        period="semester",
        seat="seat-a",
        os_name="linux",
        run_cmd=fake_run,
        dns_resolver=lambda host, port: [(0, 0, 0, "", ("192.0.2.10", 0))],
        portal_opener=_FakeOpener(_FakeResponse(204)),  # type: ignore[arg-type]
    )

    csv_path = tmp_path / "measurements.csv"
    measure.append_csv_row(csv_path, row)
    summary = measure.format_summary_line(row)
    print(summary)
    captured = capsys.readouterr()

    raw_csv = csv_path.read_text(encoding="utf-8")
    combined_text = raw_csv + "\n" + captured.out + "\n" + captured.err

    for secret in (
        "SecretLibraryHotspot",
        "SecretCampusWifi",
        "StrangerPhoneHotspot",
        "AnotherPersonalHotspot",
        "02:aa:bb:cc:dd:ee",
        "02:11:22:33:44:55",
        "02:66:77:88:99:aa",
        "02:bb:cc:dd:ee:ff",
    ):
        assert secret.lower() not in combined_text.lower()

    assert row["rssi_dbm"] == "-57"
    assert row["wifi_channel"] == "36"
    assert len(row["bssid_hash"]) == 12
    assert row["nearby_ap_count"] == "2"

    # CSV가 정상적으로 파싱되고 헤더에 SSID 열이 없는지 확인한다.
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames is not None
        assert all(name.lower() != "ssid" and "essid" not in name.lower() for name in reader.fieldnames)
        assert "bssid_hash" in reader.fieldnames
        assert "bssid" not in reader.fieldnames
        rows = list(reader)
        assert len(rows) == 1


def test_macos_system_profiler_and_wdutil_do_not_leak_ssid() -> None:
    info = measure.parse_macos_system_profiler(MACOS_SYSTEM_PROFILER_OUTPUT)
    assert info.rssi_dbm == -54
    assert info.wifi_channel == 36
    assert info.bssid_hash == measure.hash_bssid("02:aa:bb:cc:dd:ee")
    assert info.nearby_ap_count == 3

    w_rssi, w_ch, w_bssid = measure.parse_macos_wdutil_info(MACOS_WDUTIL_OUTPUT)
    assert w_rssi == -58
    assert w_ch == 36
    assert w_bssid == measure.hash_bssid("02:aa:bb:cc:dd:ee")


def test_speed_test_guardrails() -> None:
    with pytest.raises(ValueError):
        measure.validate_speed_options(True, None, 1024, 300.0)
    with pytest.raises(ValueError):
        measure.validate_speed_options(True, "ftp://example.com/file", 1024, 300.0)
    with pytest.raises(ValueError):
        measure.validate_speed_options(True, "https://example.com/file", measure.HARD_SPEED_MAX_BYTES + 1, 300.0)
    with pytest.raises(ValueError):
        measure.validate_speed_options(True, "https://example.com/file", 1024, 60.0)

    # 최소 간격이 지나지 않으면 속도 측정을 건너뛴다.
    now = datetime(2026, 3, 16, 12, 0, 0, tzinfo=timezone.utc)
    recent = now - timedelta(seconds=100)
    row, updated = measure.measure_once(
        os_name="linux",
        run_cmd=lambda cmd, timeout=5.0: _completed(returncode=1),
        dns_resolver=lambda host, port: [],
        portal_opener=_FakeOpener(_FakeResponse(204)),  # type: ignore[arg-type]
        speed_test=True,
        speed_url="https://example.com/test.bin",
        speed_max_bytes=1024,
        speed_min_interval=300.0,
        last_speed_test_at=recent,
        now=now,
        speed_opener=_FakeOpener(_FakeResponse(200, b"a" * 1024)),  # type: ignore[arg-type]
    )
    assert row["download_mbps"] == ""
    assert updated == recent


def test_permission_errors_leave_blank_and_continue(tmp_path: Path) -> None:
    def failing_run(cmd: object, timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
        raise PermissionError("not allowed")

    row, _ = measure.measure_once(
        os_name="linux",
        run_cmd=failing_run,
        dns_resolver=lambda host, port: (_ for _ in ()).throw(OSError("dns blocked")),
        portal_opener=_FakeOpener(OSError("network blocked")),  # type: ignore[arg-type]
        proc_route_path=tmp_path / "missing_route",
        proc_wireless_path=tmp_path / "missing_wireless",
    )
    assert row["gateway_ip"] == ""
    assert row["gw_ping_avg_ms"] == ""
    assert row["ext_ping_avg_ms"] == ""
    assert row["dns_ms"] == ""
    assert row["portal_status"] == "offline"
    assert row["rssi_dbm"] == ""
    assert row["nearby_ap_count"] == ""


def test_speed_test_failure_updates_last_attempt_and_persists_in_csv(tmp_path: Path) -> None:
    now = datetime(2026, 3, 16, 12, 0, 0, tzinfo=timezone.utc)
    row1, updated1 = measure.measure_once(
        os_name="linux",
        run_cmd=lambda cmd, timeout=5.0: _completed(returncode=1),
        dns_resolver=lambda host, port: [],
        portal_opener=_FakeOpener(_FakeResponse(204)),  # type: ignore[arg-type]
        speed_test=True,
        speed_url="https://example.com/test.bin",
        speed_max_bytes=1024,
        speed_min_interval=300.0,
        last_speed_test_at=None,
        now=now,
        speed_opener=_FakeOpener(OSError("download failed")),  # type: ignore[arg-type]
        proc_route_path=tmp_path / "missing_route",
        proc_wireless_path=tmp_path / "missing_wireless",
    )
    assert row1["download_mbps"] == ""
    assert row1["speed_test_status"] == "failed"
    assert updated1 == now

    csv_path = tmp_path / "measurements.csv"
    measure.append_csv_row(csv_path, row1)

    # 별도 프로세스(systemd timer 등)로 다시 실행했다고 가정하고 CSV에서 마지막 시도 시각을 읽는다.
    reloaded = measure.find_last_speed_test_timestamp(csv_path)
    assert reloaded == now

    # 최소 간격(300초) 전이면 실패 후에도 재시도하지 않는다.
    called = False

    class _CountingOpener:
        def open(self, request: object, timeout: float = 5.0) -> object:
            nonlocal called
            called = True
            return _FakeResponse(200, b"a" * 1024)

    row2, updated2 = measure.measure_once(
        os_name="linux",
        run_cmd=lambda cmd, timeout=5.0: _completed(returncode=1),
        dns_resolver=lambda host, port: [],
        portal_opener=_FakeOpener(_FakeResponse(204)),  # type: ignore[arg-type]
        speed_test=True,
        speed_url="https://example.com/test.bin",
        speed_max_bytes=1024,
        speed_min_interval=300.0,
        last_speed_test_at=reloaded,
        now=now + timedelta(seconds=120),
        speed_opener=_CountingOpener(),  # type: ignore[arg-type]
        proc_route_path=tmp_path / "missing_route",
        proc_wireless_path=tmp_path / "missing_wireless",
    )
    assert not called
    assert row2["download_mbps"] == ""
    assert row2["speed_test_status"] == ""
    assert updated2 == now


def test_default_ping_count_is_20_and_interval_min_60(monkeypatch: pytest.MonkeyPatch) -> None:
    assert measure.DEFAULT_PING_COUNT == 20
    assert measure.MIN_INTERVAL_SEC == 60.0

    monkeypatch.setattr(measure.platform, "system", lambda: "Linux")
    with pytest.raises(SystemExit) as exc_info:
        measure.main(["--interval", "10"])
    assert exc_info.value.code == 2


def test_unsupported_os_exits_without_writing_csv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(measure.platform, "system", lambda: "Windows")
    csv_path = tmp_path / "should_not_exist.csv"
    rc = measure.main(["--output", str(csv_path)])
    captured = capsys.readouterr()
    assert rc == 2
    assert "지원하지 않는 운영체제" in captured.err
    assert not csv_path.exists()


def test_measure_once_handles_naive_last_speed_timestamp() -> None:
    now = datetime(2026, 3, 16, 12, 0, 0, tzinfo=timezone.utc)
    naive_prev = datetime(2026, 3, 16, 11, 59, 0)
    row, updated = measure.measure_once(
        os_name="linux",
        run_cmd=lambda cmd, timeout=5.0: _completed(returncode=1),
        dns_resolver=lambda host, port: [],
        portal_opener=_FakeOpener(_FakeResponse(204)),  # type: ignore[arg-type]
        speed_test=True,
        speed_url="https://example.com/test.bin",
        speed_max_bytes=1024,
        speed_min_interval=300.0,
        last_speed_test_at=naive_prev,
        now=now,
        speed_opener=_FakeOpener(_FakeResponse(200, b"a" * 1024)),  # type: ignore[arg-type]
    )
    assert row["download_mbps"] == ""
    assert updated == naive_prev
