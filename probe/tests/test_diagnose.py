"""probe/diagnose.py 단위 시험."""

from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from probe import diagnose


def _make_row(
    *,
    period: str = "vacation",
    portal: str = "logged_in",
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


def _vacation_rows(count: int = 20, *, with_speed: bool = False) -> list[dict[str, str]]:
    return [
        _make_row(
            period="vacation",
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
    normal = diagnose.classify_row(_make_row(period="semester", gw_p95="5.0", ext_p95="18.5", dns_ms="22.0", download_mbps="48.0"), baseline)
    assert normal.verdict == diagnose.VERDICT_NORMAL

    # 로그인 풀림 -> 판정 제외
    logged_out = diagnose.classify_row(_make_row(period="exam", portal="login_required", gw_p95="100.0", ext_p95="100.0"), baseline)
    assert logged_out.verdict == diagnose.VERDICT_EXCLUDED

    # 연결 없음 -> 판정 제외
    offline = diagnose.classify_row(_make_row(period="exam", portal="offline", gw_p95="", ext_p95="", gw_loss="100", ext_loss="100"), baseline)
    assert offline.verdict == diagnose.VERDICT_EXCLUDED

    # 게이트웨이만 느리고 외부 정상 -> ICMP 응답 지연 의심으로 판정 제외
    gw_only = diagnose.classify_row(_make_row(period="semester", gw_p95="80.0", ext_p95="18.0"), baseline)
    assert gw_only.verdict == diagnose.VERDICT_EXCLUDED
    assert "ICMP" in gw_only.reason


def test_logged_out_rows_excluded_from_baseline_and_summary() -> None:
    rows = _vacation_rows(20)
    # 극단적으로 느린 비로그인 행을 섞어도 기준값이 망가지지 않아야 한다.
    rows.append(_make_row(period="vacation", portal="login_required", gw_p95="9999.0", ext_p95="9999.0"))
    rows.extend(
        _make_row(period="exam", gw_p95="45.0", ext_p95="95.0", gw_loss="20.0", ext_loss="20.0")
        for _ in range(20)
    )
    rows.append(_make_row(period="exam", portal="login_required", gw_p95="5.0", ext_p95="15.0"))

    result = diagnose.diagnose_dataset(rows, min_samples=20)
    assert result["status"] == "ok"
    assert result["excluded_login_or_offline"] == 2
    assert result["baseline"]["gw_p95_threshold_ms"] < 50.0

    exam = next(item for item in result["periods"] if item["period"] == "exam")
    assert exam["verdict"] == diagnose.VERDICT_WIFI
    assert exam["excluded_login_or_offline"] == 1
    assert exam["logged_in_valid_rows"] == 20

    report = diagnose.format_report(result)
    assert "ICMP" in report


def test_virtual_sample_csv_diagnoses_cleanly() -> None:
    sample_path = Path(__file__).resolve().parents[1] / "examples" / "가상데이터_예시.csv"
    rows = diagnose.load_csv_rows(sample_path)
    result = diagnose.diagnose_dataset(rows, min_samples=20)
    assert result["status"] == "ok"
    assert result["excluded_login_or_offline"] == 4
    by_period = {p["period"]: p for p in result["periods"]}
    assert by_period["vacation"]["verdict"] == diagnose.VERDICT_NORMAL
    assert by_period["semester"]["verdict"] == diagnose.VERDICT_UPSTREAM
    assert by_period["exam"]["verdict"] == diagnose.VERDICT_WIFI
