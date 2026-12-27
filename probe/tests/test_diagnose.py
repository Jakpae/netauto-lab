"""probe/diagnose.py 단위 시험."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from probe import diagnose, measure


def _make_row(
    *,
    period: str = "vacation",
    portal: str = "logged_in",
    gateway_ip: str = "192.0.2.1",
    os_name: str = "darwin",
    gw_p95: str = "5.0",
    ext_p95: str = "18.0",
    gw_loss: str = "0.0",
    ext_loss: str = "0.0",
    dns_ms: str = "20.0",
    download_mbps: str = "",
    ts: str = "2026-01-10T10:00:00+09:00",
    seat: str = "seat-a",
) -> dict[str, str]:
    return {
        "timestamp": ts,
        "period": period,
        "seat": seat,
        "os": os_name,
        "gateway_ip": gateway_ip,
        "portal_status": portal,
        "gw_ping_p95_ms": gw_p95,
        "gw_ping_avg_ms": gw_p95,
        "gw_ping_loss_pct": gw_loss,
        "ext_ping_p95_ms": ext_p95,
        "ext_ping_avg_ms": ext_p95,
        "ext_ping_loss_pct": ext_loss,
        "dns_ms": dns_ms,
        "download_mbps": download_mbps,
    }


def _vacation_rows(
    count: int = 20,
    *,
    seat: str = "seat-a",
    os_name: str = "darwin",
    with_speed: bool = False,
) -> list[dict[str, str]]:
    return [
        _make_row(
            period="vacation",
            seat=seat,
            os_name=os_name,
            gw_p95=str(4.0 + (i % 3) * 0.5),
            ext_p95=str(17.0 + (i % 4) * 0.5),
            dns_ms=str(20.0 + (i % 5)),
            download_mbps="50.0" if with_speed else "",
            ts=f"2026-01-10T{9 + (i % 10):02d}:00:00+09:00",
        )
        for i in range(count)
    ]


def test_insufficient_vacation_samples_holds_verdict() -> None:
    rows = _vacation_rows(5)
    result = diagnose.diagnose_dataset(rows, min_samples=20)
    assert result["status"] == "insufficient_samples"
    assert result["baseline"] is None
    assert "표본 부족으로 판정 보류" in result["message"]
    report = diagnose.format_report(result)
    assert "ICMP" in report


def test_classify_rules_all_verdicts() -> None:
    baseline = diagnose.compute_baseline_from_vacation(_vacation_rows(20, with_speed=True), min_samples=20)
    assert baseline is not None

    # 기본 20회 중 1개 손실(5.0%)만으로는 '느림' 판정이 나지 않는다.
    assert baseline.gw_loss_threshold_pct == 5.0
    assert baseline.ext_loss_threshold_pct == 5.0
    one_drop = diagnose.classify_row(
        _make_row(period="semester", gw_p95="5.0", ext_p95="18.0", gw_loss="5.0", ext_loss="5.0"),
        baseline,
    )
    assert one_drop.verdict == diagnose.VERDICT_NORMAL

    # 2개 손실(10.0%)부터는 느림으로 판정한다.
    two_drops = diagnose.classify_row(
        _make_row(period="exam", gw_p95="5.0", ext_p95="18.0", gw_loss="10.0", ext_loss="10.0"),
        baseline,
    )
    assert two_drops.verdict == diagnose.VERDICT_WIFI

    # 둘 다 느림 -> 와이파이 구간
    wifi = diagnose.classify_row(_make_row(period="exam", gw_p95="40.0", ext_p95="80.0"), baseline)
    assert wifi.verdict == diagnose.VERDICT_WIFI

    # 게이트웨이 정상, 외부 느림 -> 학교망·외부 회선
    upstream = diagnose.classify_row(_make_row(period="semester", gw_p95="5.0", ext_p95="90.0"), baseline)
    assert upstream.verdict == diagnose.VERDICT_UPSTREAM

    # 둘 다 정상, DNS 느림 -> DNS·로그인·속도 제한
    dns_slow = diagnose.classify_row(_make_row(period="semester", gw_p95="5.0", ext_p95="18.0", dns_ms="500.0"), baseline)
    assert dns_slow.verdict == diagnose.VERDICT_DNS_PORTAL_THROTTLE

    # 둘 다 정상, 속도 저하 -> DNS·로그인·속도 제한
    speed_slow = diagnose.classify_row(
        _make_row(period="semester", gw_p95="5.0", ext_p95="18.0", dns_ms="22.0", download_mbps="5.0"),
        baseline,
    )
    assert speed_slow.verdict == diagnose.VERDICT_DNS_PORTAL_THROTTLE

    # 둘 다 정상 -> 정상
    normal = diagnose.classify_row(
        _make_row(period="semester", gw_p95="5.0", ext_p95="18.5", dns_ms="22.0", download_mbps="48.0"),
        baseline,
    )
    assert normal.verdict == diagnose.VERDICT_NORMAL

    # 로그인 풀림 -> 판정 제외
    logged_out = diagnose.classify_row(
        _make_row(period="exam", portal="login_required", gw_p95="100.0", ext_p95="100.0"),
        baseline,
    )
    assert logged_out.verdict == diagnose.VERDICT_EXCLUDED

    # 게이트웨이만 느리고 외부 정상 -> ICMP 응답 지연 의심으로 판정 제외
    gw_only = diagnose.classify_row(_make_row(period="semester", gw_p95="80.0", ext_p95="18.0"), baseline)
    assert gw_only.verdict == diagnose.VERDICT_EXCLUDED
    assert "ICMP" in gw_only.reason


def test_offline_rows_classified_by_ping_and_no_gateway_counted_separately() -> None:
    baseline = diagnose.compute_baseline_from_vacation(_vacation_rows(20), min_samples=20)
    assert baseline is not None

    # offline + 게이트웨이/외부 모두 실패 -> 와이파이 구간
    off_wifi = diagnose.classify_row(
        _make_row(period="exam", portal="offline", gw_p95="", ext_p95="", gw_loss="100.0", ext_loss="100.0"),
        baseline,
    )
    assert off_wifi.verdict == diagnose.VERDICT_WIFI

    # offline + 게이트웨이 정상, 외부 실패 -> 학교망·외부 회선
    off_up = diagnose.classify_row(
        _make_row(period="exam", portal="offline", gw_p95="5.0", ext_p95="", gw_loss="0.0", ext_loss="100.0"),
        baseline,
    )
    assert off_up.verdict == diagnose.VERDICT_UPSTREAM

    # offline + 두 ping 정상, 포털 확인만 실패 -> DNS·로그인·속도 제한
    off_portal = diagnose.classify_row(
        _make_row(period="exam", portal="offline", gw_p95="5.0", ext_p95="18.0", gw_loss="0.0", ext_loss="0.0"),
        baseline,
    )
    assert off_portal.verdict == diagnose.VERDICT_DNS_PORTAL_THROTTLE

    # offline + 게이트웨이 미탐지 -> 연결 없음으로 별도 집계
    off_no_gw = diagnose.classify_row(
        _make_row(period="exam", portal="offline", gateway_ip="", gw_p95="", ext_p95="", gw_loss="", ext_loss="100.0"),
        baseline,
    )
    assert off_no_gw.verdict == diagnose.VERDICT_NO_CONNECTION

    # 시기 요약에서 offline 장애 행이 제외되지 않고 반영되며, 연결 없음은 건수·비율로 보고된다.
    rows = _vacation_rows(20)
    rows.extend(
        _make_row(period="exam", portal="offline", gw_p95="", ext_p95="", gw_loss="100.0", ext_loss="100.0")
        for _ in range(18)
    )
    rows.extend(
        _make_row(period="exam", portal="offline", gateway_ip="", gw_p95="", ext_p95="", gw_loss="", ext_loss="100.0")
        for _ in range(2)
    )
    rows.append(
        _make_row(period="exam", portal="login_required", gw_p95="5.0", ext_p95="15.0")
    )
    rows.extend(
        _make_row(period="exam", portal="logged_in", gw_p95="5.0", ext_p95="18.0")
        for _ in range(2)
    )

    result = diagnose.diagnose_dataset(rows, min_samples=20)
    exam = next(item for item in result["periods"] if item["period"] == "exam")
    assert exam["verdict"] == diagnose.VERDICT_WIFI
    assert exam["offline_diagnosed_rows"] == 18
    assert exam["no_connection_rows"] == 2
    assert exam["no_connection_ratio_pct"] == pytest.approx(8.7, abs=0.01)
    assert exam["excluded_login_required"] == 1
    assert exam["judged_rows"] == 20


def test_logged_out_rows_excluded_from_baseline_and_offline_not_in_baseline() -> None:
    rows = _vacation_rows(20)
    rows.append(_make_row(period="vacation", portal="login_required", gw_p95="9999.0", ext_p95="9999.0"))
    rows.append(_make_row(period="vacation", portal="offline", gw_p95="8888.0", ext_p95="8888.0"))
    result = diagnose.diagnose_dataset(rows, min_samples=20)
    assert result["status"] == "ok"
    assert result["baseline"]["vacation_samples"] == 20
    assert result["baseline"]["gw_p95_threshold_ms"] < 50.0


def test_warns_and_splits_by_seat_and_warns_on_mixed_os() -> None:
    rows = _vacation_rows(20, seat="seat-a", os_name="darwin")
    rows.extend(_vacation_rows(20, seat="seat-b", os_name="linux"))
    rows.extend(
        _make_row(period="exam", seat="seat-a", os_name="darwin", gw_p95="45.0", ext_p95="90.0")
        for _ in range(20)
    )

    result = diagnose.diagnose_dataset(rows, min_samples=20, seat_selected=False)
    assert any("여러 자리" in w for w in result["warnings"])
    assert any("여러 운영체제" in w for w in result["warnings"])
    assert set(result["by_seat"]) == {"seat-a", "seat-b"}
    assert result["by_seat"]["seat-a"]["status"] == "ok"
    assert result["by_seat"]["seat-b"]["status"] == "ok"

    report = diagnose.format_report(result)
    assert "[경고]" in report
    assert "자리: seat-a" in report
    assert "자리: seat-b" in report


def test_virtual_sample_csv_diagnoses_cleanly() -> None:
    sample_path = Path(__file__).resolve().parents[1] / "examples" / "virtual_sample.csv"
    rows = diagnose.load_csv_rows(sample_path)
    result = diagnose.diagnose_dataset(rows, min_samples=20)
    assert result["status"] == "ok"
    # semester login_required 2건 + exam login_required 1건 = 3건 제외
    assert result["excluded_login_required"] == 3
    by_period = {p["period"]: p for p in result["periods"]}
    assert by_period["vacation"]["verdict"] == diagnose.VERDICT_NORMAL
    assert by_period["semester"]["verdict"] == diagnose.VERDICT_UPSTREAM
    # exam offline 1건(게이트웨이 있음, 100% 손실)도 제외되지 않고 와이파이 구간으로 잡힌다.
    assert by_period["exam"]["verdict"] == diagnose.VERDICT_WIFI
    assert by_period["exam"]["offline_diagnosed_rows"] == 1


def test_diagnose_old_csv_without_new_columns() -> None:
    # 와이파이 혼잡 열이 없던 때의 CSV처럼 새 열을 뺀다.
    lab_csv = Path(__file__).resolve().parents[2] / "labs" / "05-congestion" / "results" / "run-1" / "probe.csv"
    rows = [
        {key: value for key, value in row.items() if key not in measure.NEW_CSV_COLUMNS}
        for row in diagnose.load_csv_rows(lab_csv)
    ]
    result = diagnose.diagnose_dataset(rows, min_samples=3)
    assert result["status"] == "ok"
    assert result["wifi_power_save_modes"] == []
    assert not any("절전" in w for w in result["warnings"])
    for item in result["periods"]:
        assert item["channel_util_median_pct"] is None
        assert item["channel_util_count"] == 0
        assert item["ap_station_count_median"] is None
        assert item["ap_station_count_count"] == 0
        assert item["snr_median_db"] is None
        assert item["snr_count"] == 0
    report = diagnose.format_report(result)
    assert "무선 혼잡 참고" not in report


def test_diagnose_reports_congestion_medians_and_counts() -> None:
    rows = _vacation_rows(20)
    for idx, row in enumerate(rows):
        row["channel_util_pct"] = str(10 + idx) if idx < 5 else ""
        row["ap_station_count"] = str(2 + idx) if idx < 4 else ""
        row["snr_db"] = str(30 + idx) if idx < 3 else ""
        row["wifi_power_save"] = "off"

    result = diagnose.diagnose_dataset(rows, min_samples=20)
    vac = result["periods"][0]
    assert vac["channel_util_median_pct"] == 12.0
    assert vac["channel_util_count"] == 5
    assert vac["ap_station_count_median"] == 3.5
    assert vac["ap_station_count_count"] == 4
    assert vac["snr_median_db"] == 31.0
    assert vac["snr_count"] == 3
    assert not any("절전" in w for w in result["warnings"])

    report = diagnose.format_report(result)
    assert "무선 혼잡 참고(중앙값, 판정 미반영)" in report
    assert "n=5" in report
    assert "n=4" in report
    assert "n=3" in report


def test_diagnose_warns_on_power_save_on_and_mixed() -> None:
    rows_on = _vacation_rows(20)
    for row in rows_on:
        row["wifi_power_save"] = "on"
    res_on = diagnose.diagnose_dataset(rows_on, min_samples=20)
    assert any("절전" in w and "on" in w for w in res_on["warnings"])
    assert res_on["wifi_power_save_modes"] == ["on"]

    rows_mixed = _vacation_rows(20)
    for idx, row in enumerate(rows_mixed):
        row["wifi_power_save"] = "on" if idx % 2 == 0 else "off"
    res_mixed = diagnose.diagnose_dataset(rows_mixed, min_samples=20)
    assert any("섞여" in w and "on" in w and "off" in w for w in res_mixed["warnings"])
    assert res_mixed["wifi_power_save_modes"] == ["off", "on"]


def _spiky_vacation_rows() -> list[dict[str, str]]:
    """평소에는 빠르지만 20번 중 4번은 p95가 크게 튀는 방학 데이터."""
    rows = _vacation_rows(20)
    for i, row in enumerate(rows):
        row["gw_ping_median_ms"] = str(5.0 + i % 3)
        row["ext_ping_median_ms"] = str(30.0 + i % 3)
        if i % 5 == 0:
            row["gw_ping_p95_ms"] = "130.0"
            row["ext_ping_p95_ms"] = "170.0"
    return rows


def _with_medians(row: dict[str, str], gw: str, ext: str) -> dict[str, str]:
    return {**row, "gw_ping_median_ms": gw, "ext_ping_median_ms": ext}


def test_spiky_baseline_still_detects_constant_slowness_by_median() -> None:
    baseline = diagnose.compute_baseline_from_vacation(_spiky_vacation_rows())
    assert baseline is not None
    slow = _make_row(period="exam", gw_p95="90.0", ext_p95="120.0")
    # 튄 값 때문에 p95 기준이 올라가 중앙값이 없으면 놓친다.
    assert baseline.gw_p95_threshold_ms > 90.0
    assert diagnose.classify_row(slow, baseline).verdict == diagnose.VERDICT_NORMAL
    assert diagnose.classify_row(_with_medians(slow, "60.0", "85.0"), baseline).verdict == diagnose.VERDICT_WIFI
    upstream = _make_row(period="exam", gw_p95="12.0", ext_p95="120.0")
    assert (
        diagnose.classify_row(_with_medians(upstream, "6.0", "85.0"), baseline).verdict
        == diagnose.VERDICT_UPSTREAM
    )


def test_occasional_spike_with_normal_median_stays_normal() -> None:
    baseline = diagnose.compute_baseline_from_vacation(_spiky_vacation_rows())
    assert baseline is not None
    row = _with_medians(_make_row(period="exam", gw_p95="130.0", ext_p95="170.0"), "6.0", "31.0")
    assert diagnose.classify_row(row, baseline).verdict == diagnose.VERDICT_NORMAL


def test_missing_median_column_uses_p95_only() -> None:
    baseline = diagnose.compute_baseline_from_vacation(_vacation_rows(20))
    assert baseline is not None
    assert baseline.gw_median_threshold_ms is None
    assert baseline.ext_median_threshold_ms is None
