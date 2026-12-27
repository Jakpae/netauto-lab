#!/usr/bin/env python3
"""도서관 와이파이 측정 CSV를 읽어 구간별 원인을 판정하는 스크립트.

방학(vacation) 데이터의 분포로 기준값을 정하고, README의 판정 표에 따라
와이파이 구간 / 학교망·외부 회선 / DNS·로그인·속도 제한 / 정상 / 판정 제외로 나눈다.

표준 라이브러리만 사용하며 Python 3.11 이상에서 동작한다.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any, Sequence

DEFAULT_MIN_SAMPLES = 20

VERDICT_WIFI = "와이파이 구간"
VERDICT_UPSTREAM = "학교망·외부 회선"
VERDICT_DNS_PORTAL_THROTTLE = "DNS·로그인·속도 제한"
VERDICT_NORMAL = "정상"
VERDICT_EXCLUDED = "판정 제외"
VERDICT_PENDING = "표본 부족으로 판정 보류"

PERIOD_ORDER = ("vacation", "semester", "exam")

ICMP_LIMITATION_NOTICE = (
    "한계: 게이트웨이가 ICMP(ping) 응답의 우선순위를 낮추거나 제한하도록 설정돼 있으면, "
    "실제 와이파이가 정상이어도 게이트웨이 ping이 느리게 나와 와이파이 구간 문제처럼 보일 수 있다. "
    "가능하면 같은 구간의 유선 연결 측정값과 비교해 확인한다."
)


@dataclass(frozen=True)
class BaselineThresholds:
    """방학(vacation) 데이터 분포에서 계산한 기준값."""

    vacation_samples: int
    gw_p95_median_ms: float
    gw_p95_95th_ms: float
    gw_p95_threshold_ms: float
    gw_loss_threshold_pct: float
    ext_p95_median_ms: float
    ext_p95_95th_ms: float
    ext_p95_threshold_ms: float
    ext_loss_threshold_pct: float
    dns_median_ms: float | None
    dns_threshold_ms: float | None
    speed_p25_mbps: float | None
    speed_threshold_mbps: float | None


@dataclass(frozen=True)
class RowDiagnosis:
    """측정 1행에 대한 판정 결과."""

    timestamp: str
    period: str
    verdict: str
    reason: str


@dataclass(frozen=True)
class PeriodSummary:
    """시기별 통계와 종합 판정."""

    period: str
    total_rows: int
    logged_in_valid_rows: int
    excluded_login_or_offline: int
    excluded_other: int
    status: str
    verdict: str
    verdict_counts: dict[str, int]
    gw_p95_median_ms: float | None
    ext_p95_median_ms: float | None
    gw_loss_avg_pct: float | None
    ext_loss_avg_pct: float | None
    dns_median_ms: float | None
    rssi_median_dbm: float | None
    nearby_ap_median: float | None
    icmp_gateway_suspect_rows: int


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


def _to_float(raw: str | None) -> float | None:
    """빈 문자열이 아니면 float로 변환한다."""
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _row_gw_latency(row: dict[str, str]) -> float | None:
    """게이트웨이 지연 대표값(p95 우선, 없으면 평균)을 읽는다."""
    val = _to_float(row.get("gw_ping_p95_ms"))
    if val is not None:
        return val
    return _to_float(row.get("gw_ping_avg_ms"))


def _row_ext_latency(row: dict[str, str]) -> float | None:
    """외부 지연 대표값(p95 우선, 없으면 평균)을 읽는다."""
    val = _to_float(row.get("ext_ping_p95_ms"))
    if val is not None:
        return val
    return _to_float(row.get("ext_ping_avg_ms"))


def _has_ping_result(latency: float | None, loss: float | None) -> bool:
    """지연값이나 손실률(예: 100% 손실) 중 하나라도 있으면 ping 결과가 있다고 본다."""
    return latency is not None or loss is not None


def load_csv_rows(csv_path: Path, seat: str | None = None) -> list[dict[str, str]]:
    """CSV 파일을 읽어 행 목록을 돌려준다. seat를 지정하면 해당 자리만 거른다."""
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [dict(row) for row in reader]
    if seat:
        rows = [row for row in rows if (row.get("seat") or "").strip() == seat]
    return rows


def is_logged_in_row(row: dict[str, str]) -> bool:
    """캡티브 포털 로그인 상태가 정상(logged_in)인 행인지 확인한다."""
    return (row.get("portal_status") or "").strip() == "logged_in"


def compute_baseline_from_vacation(
    rows: Sequence[dict[str, str]],
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> BaselineThresholds | None:
    """방학(vacation) 데이터 중 로그인 상태인 정상 행의 분포로 기준값을 계산한다.

    유효 표본이 min_samples보다 적으면 기준값을 만들지 않고 None을 돌려준다.
    """
    gw_latencies: list[float] = []
    ext_latencies: list[float] = []
    gw_losses: list[float] = []
    ext_losses: list[float] = []
    dns_values: list[float] = []
    speed_values: list[float] = []
    valid_count = 0

    for row in rows:
        if (row.get("period") or "").strip() != "vacation":
            continue
        if not is_logged_in_row(row):
            continue
        gw_lat = _row_gw_latency(row)
        ext_lat = _row_ext_latency(row)
        gw_loss = _to_float(row.get("gw_ping_loss_pct"))
        ext_loss = _to_float(row.get("ext_ping_loss_pct"))
        if gw_lat is None or ext_lat is None:
            continue

        valid_count += 1
        gw_latencies.append(gw_lat)
        ext_latencies.append(ext_lat)
        gw_losses.append(gw_loss if gw_loss is not None else 0.0)
        ext_losses.append(ext_loss if ext_loss is not None else 0.0)

        dns_val = _to_float(row.get("dns_ms"))
        if dns_val is not None:
            dns_values.append(dns_val)
        speed_val = _to_float(row.get("download_mbps"))
        if speed_val is not None:
            speed_values.append(speed_val)

    if valid_count < min_samples:
        return None

    gw_med = statistics.median(gw_latencies)
    gw_95 = compute_percentile(gw_latencies, 95.0)
    ext_med = statistics.median(ext_latencies)
    ext_95 = compute_percentile(ext_latencies, 95.0)
    gw_loss_95 = compute_percentile(gw_losses, 95.0)
    ext_loss_95 = compute_percentile(ext_losses, 95.0)

    # 방학 분포의 95백분위수에 여유 배수(1.5배)를 두되, 값이 매우 작을 때의
    # 미세한 흔들림으로 오판하지 않도록 중앙값 + 10ms 하한을 함께 쓴다.
    gw_threshold = max(gw_95 * 1.5, gw_med + 10.0)
    ext_threshold = max(ext_95 * 1.5, ext_med + 10.0)
    gw_loss_threshold = max(gw_loss_95 + 2.0, 2.0)
    ext_loss_threshold = max(ext_loss_95 + 2.0, 2.0)

    dns_med: float | None = None
    dns_threshold: float | None = None
    if dns_values:
        dns_med = statistics.median(dns_values)
        dns_95 = compute_percentile(dns_values, 95.0)
        dns_threshold = max(dns_95 * 2.0, dns_med + 50.0)

    speed_p25: float | None = None
    speed_threshold: float | None = None
    if speed_values:
        speed_p25 = compute_percentile(speed_values, 25.0)
        speed_threshold = speed_p25 * 0.5

    return BaselineThresholds(
        vacation_samples=valid_count,
        gw_p95_median_ms=round(gw_med, 3),
        gw_p95_95th_ms=round(gw_95, 3),
        gw_p95_threshold_ms=round(gw_threshold, 3),
        gw_loss_threshold_pct=round(gw_loss_threshold, 2),
        ext_p95_median_ms=round(ext_med, 3),
        ext_p95_95th_ms=round(ext_95, 3),
        ext_p95_threshold_ms=round(ext_threshold, 3),
        ext_loss_threshold_pct=round(ext_loss_threshold, 2),
        dns_median_ms=round(dns_med, 3) if dns_med is not None else None,
        dns_threshold_ms=round(dns_threshold, 3) if dns_threshold is not None else None,
        speed_p25_mbps=round(speed_p25, 3) if speed_p25 is not None else None,
        speed_threshold_mbps=round(speed_threshold, 3) if speed_threshold is not None else None,
    )


def classify_row(row: dict[str, str], baseline: BaselineThresholds) -> RowDiagnosis:
    """단일 측정 행을 README 표의 기준에 따라 5가지 판정 중 하나로 분류한다."""
    ts = (row.get("timestamp") or "").strip()
    period = (row.get("period") or "").strip()
    portal = (row.get("portal_status") or "").strip()

    if portal != "logged_in":
        reason = "캡티브 포털 로그인 풀림" if portal == "login_required" else f"비로그인/연결 없음({portal or '미기록'})"
        return RowDiagnosis(timestamp=ts, period=period, verdict=VERDICT_EXCLUDED, reason=reason)

    gw_lat = _row_gw_latency(row)
    ext_lat = _row_ext_latency(row)
    gw_loss = _to_float(row.get("gw_ping_loss_pct"))
    ext_loss = _to_float(row.get("ext_ping_loss_pct"))

    if not _has_ping_result(gw_lat, gw_loss) or not _has_ping_result(ext_lat, ext_loss):
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_EXCLUDED,
            reason="게이트웨이 또는 외부 ping 값 없음",
        )

    gw_slow = (
        (gw_lat is not None and gw_lat > baseline.gw_p95_threshold_ms)
        or (gw_loss is not None and gw_loss > baseline.gw_loss_threshold_pct)
        or (gw_lat is None and gw_loss is not None and gw_loss >= 100.0)
    )
    ext_slow = (
        (ext_lat is not None and ext_lat > baseline.ext_p95_threshold_ms)
        or (ext_loss is not None and ext_loss > baseline.ext_loss_threshold_pct)
        or (ext_lat is None and ext_loss is not None and ext_loss >= 100.0)
    )

    if gw_slow and ext_slow:
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_WIFI,
            reason="게이트웨이 ping과 외부 ping이 모두 기준보다 느리거나 손실이 큼",
        )

    if not gw_slow and ext_slow:
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_UPSTREAM,
            reason="게이트웨이 ping은 정상이나 외부 ping이 기준보다 느리거나 손실이 큼",
        )

    if gw_slow and not ext_slow:
        # 외부로 나가는 트래픽이 게이트웨이를 거쳐도 정상이라면 무선 구간이 아니라
        # 게이트웨이가 자신에게 오는 ICMP 응답만 늦추고 있을 가능성이 크다.
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_EXCLUDED,
            reason="게이트웨이 ping만 느리고 외부 ping은 정상(게이트웨이 ICMP 응답 지연 의심)",
        )

    # 게이트웨이와 외부 ping이 모두 정상인 경우: DNS 지연·실패 또는 다운로드 속도 저하를 확인한다.
    dns_val = _to_float(row.get("dns_ms"))
    dns_slow = (
        baseline.dns_threshold_ms is not None
        and dns_val is not None
        and dns_val > baseline.dns_threshold_ms
    )
    dns_failed = baseline.dns_threshold_ms is not None and dns_val is None

    speed_val = _to_float(row.get("download_mbps"))
    speed_slow = (
        baseline.speed_threshold_mbps is not None
        and speed_val is not None
        and speed_val < baseline.speed_threshold_mbps
    )

    if dns_slow or dns_failed or speed_slow:
        reasons: list[str] = []
        if dns_failed:
            reasons.append("DNS 조회 실패")
        elif dns_slow:
            reasons.append("DNS 조회 지연")
        if speed_slow:
            reasons.append("다운로드 속도 저하")
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_DNS_PORTAL_THROTTLE,
            reason="ping은 정상이나 " + ", ".join(reasons),
        )

    return RowDiagnosis(
        timestamp=ts,
        period=period,
        verdict=VERDICT_NORMAL,
        reason="게이트웨이·외부 ping 및 DNS가 방학 기준 범위 안",
    )


def _median_or_none(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(statistics.median(values), 3)


def _mean_or_none(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(statistics.fmean(values), 2)


def _choose_period_verdict(verdict_counts: Counter[str], judged_rows: int) -> str:
    """시기 안의 판정 분포에서 대표 판정을 고른다."""
    if judged_rows <= 0:
        return VERDICT_EXCLUDED
    abnormal_labels = (VERDICT_WIFI, VERDICT_UPSTREAM, VERDICT_DNS_PORTAL_THROTTLE)
    abnormal_total = sum(verdict_counts.get(label, 0) for label in abnormal_labels)
    # 전체 유효 표본의 25% 이상이 이상 판정이면 가장 빈번한 원인을 시기 판정으로 본다.
    if abnormal_total / judged_rows >= 0.25:
        return max(abnormal_labels, key=lambda label: verdict_counts.get(label, 0))
    return VERDICT_NORMAL


def diagnose_dataset(
    rows: Sequence[dict[str, str]],
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> dict[str, Any]:
    """전체 CSV 데이터셋을 분석해 기준값, 시기별 요약, 제외 건수, 한계를 돌려준다."""
    total_rows = len(rows)
    login_excluded_rows = sum(1 for row in rows if not is_logged_in_row(row))
    vacation_valid_rows = sum(
        1
        for row in rows
        if (row.get("period") or "").strip() == "vacation"
        and is_logged_in_row(row)
        and _row_gw_latency(row) is not None
        and _row_ext_latency(row) is not None
    )

    baseline = compute_baseline_from_vacation(rows, min_samples=min_samples)

    # 나타난 시기들을 vacation -> semester -> exam -> 기타 순으로 정렬한다.
    found_periods = {(row.get("period") or "").strip() for row in rows}
    ordered_periods = [p for p in PERIOD_ORDER if p in found_periods]
    ordered_periods.extend(sorted(p for p in found_periods if p not in PERIOD_ORDER))

    if baseline is None:
        return {
            "status": "insufficient_samples",
            "message": (
                f"{VERDICT_PENDING}: 방학(vacation) 유효 표본이 {vacation_valid_rows}건으로 "
                f"최소 기준({min_samples}건)보다 적다."
            ),
            "min_samples": min_samples,
            "total_rows": total_rows,
            "excluded_login_or_offline": login_excluded_rows,
            "vacation_valid_rows": vacation_valid_rows,
            "baseline": None,
            "periods": [],
            "limitation": ICMP_LIMITATION_NOTICE,
        }

    period_summaries: list[PeriodSummary] = []
    for period in ordered_periods:
        p_rows = [row for row in rows if (row.get("period") or "").strip() == period]
        verdicts: Counter[str] = Counter()
        excluded_login = 0
        excluded_other = 0
        icmp_suspect = 0
        gw_lats: list[float] = []
        ext_lats: list[float] = []
        gw_losses: list[float] = []
        ext_losses: list[float] = []
        dns_vals: list[float] = []
        rssi_vals: list[float] = []
        ap_vals: list[float] = []

        for row in p_rows:
            diag = classify_row(row, baseline)
            verdicts[diag.verdict] += 1
            if not is_logged_in_row(row):
                excluded_login += 1
                continue
            if diag.verdict == VERDICT_EXCLUDED:
                excluded_other += 1
                if "ICMP" in diag.reason:
                    icmp_suspect += 1
                continue

            gw_lat = _row_gw_latency(row)
            ext_lat = _row_ext_latency(row)
            gw_loss = _to_float(row.get("gw_ping_loss_pct"))
            ext_loss = _to_float(row.get("ext_ping_loss_pct"))
            dns_val = _to_float(row.get("dns_ms"))
            rssi_val = _to_float(row.get("rssi_dbm"))
            ap_val = _to_float(row.get("nearby_ap_count"))

            if gw_lat is not None:
                gw_lats.append(gw_lat)
            if ext_lat is not None:
                ext_lats.append(ext_lat)
            if gw_loss is not None:
                gw_losses.append(gw_loss)
            if ext_loss is not None:
                ext_losses.append(ext_loss)
            if dns_val is not None:
                dns_vals.append(dns_val)
            if rssi_val is not None:
                rssi_vals.append(rssi_val)
            if ap_val is not None:
                ap_vals.append(ap_val)

        judged_rows = len(p_rows) - excluded_login - excluded_other
        if judged_rows < min_samples:
            p_status = "insufficient_samples"
            p_verdict = VERDICT_PENDING
        else:
            p_status = "ok"
            p_verdict = _choose_period_verdict(verdicts, judged_rows)

        period_summaries.append(
            PeriodSummary(
                period=period or "(미지정)",
                total_rows=len(p_rows),
                logged_in_valid_rows=judged_rows,
                excluded_login_or_offline=excluded_login,
                excluded_other=excluded_other,
                status=p_status,
                verdict=p_verdict,
                verdict_counts=dict(verdicts),
                gw_p95_median_ms=_median_or_none(gw_lats),
                ext_p95_median_ms=_median_or_none(ext_lats),
                gw_loss_avg_pct=_mean_or_none(gw_losses),
                ext_loss_avg_pct=_mean_or_none(ext_losses),
                dns_median_ms=_median_or_none(dns_vals),
                rssi_median_dbm=_median_or_none(rssi_vals),
                nearby_ap_median=_median_or_none(ap_vals),
                icmp_gateway_suspect_rows=icmp_suspect,
            )
        )

    return {
        "status": "ok",
        "message": "방학 기준 분포로 판정을 마쳤다.",
        "min_samples": min_samples,
        "total_rows": total_rows,
        "excluded_login_or_offline": login_excluded_rows,
        "vacation_valid_rows": vacation_valid_rows,
        "baseline": asdict(baseline),
        "periods": [asdict(item) for item in period_summaries],
        "limitation": ICMP_LIMITATION_NOTICE,
    }


def format_report(result: dict[str, Any]) -> str:
    """분석 결과를 사람이 읽기 쉬운 한국어 보고서로 정리한다."""
    lines: list[str] = []
    lines.append("=== 도서관 와이파이 구간별 판정 결과 ===")
    lines.append(
        f"전체 행: {result['total_rows']}건 | "
        f"비로그인·연결 없음 제외: {result['excluded_login_or_offline']}건 | "
        f"최소 표본 기준: {result['min_samples']}건"
    )

    if result["status"] != "ok" or result["baseline"] is None:
        lines.append("")
        lines.append(result["message"])
        lines.append("방학(vacation) 기간의 로그인 상태 표본을 더 모은 뒤 다시 판정한다.")
        lines.append("")
        lines.append(f"[주의] {result['limitation']}")
        return "\n".join(lines)

    base = result["baseline"]
    lines.append("")
    lines.append("[방학(vacation) 기준값]")
    lines.append(f"- 유효 표본: {base['vacation_samples']}건")
    lines.append(
        f"- 게이트웨이 ping p95: 중앙값 {base['gw_p95_median_ms']} ms, "
        f"95백분위 {base['gw_p95_95th_ms']} ms -> 느림 기준 > {base['gw_p95_threshold_ms']} ms "
        f"(손실률 > {base['gw_loss_threshold_pct']}%)"
    )
    lines.append(
        f"- 외부 ping p95: 중앙값 {base['ext_p95_median_ms']} ms, "
        f"95백분위 {base['ext_p95_95th_ms']} ms -> 느림 기준 > {base['ext_p95_threshold_ms']} ms "
        f"(손실률 > {base['ext_loss_threshold_pct']}%)"
    )
    if base["dns_threshold_ms"] is not None:
        lines.append(
            f"- DNS 조회: 중앙값 {base['dns_median_ms']} ms -> 지연 기준 > {base['dns_threshold_ms']} ms"
        )
    if base["speed_threshold_mbps"] is not None:
        lines.append(
            f"- 다운로드 속도: 하위 25% {base['speed_p25_mbps']} Mbps -> 저하 기준 < {base['speed_threshold_mbps']} Mbps"
        )

    lines.append("")
    lines.append("[시기별 판정]")
    for item in result["periods"]:
        lines.append(f"\n* 시기: {item['period']} -> {item['verdict']}")
        lines.append(
            f"  표본: 전체 {item['total_rows']}건 / 판정 대상 {item['logged_in_valid_rows']}건 / "
            f"비로그인 제외 {item['excluded_login_or_offline']}건 / 기타 제외 {item['excluded_other']}건"
        )
        if item["gw_p95_median_ms"] is not None or item["ext_p95_median_ms"] is not None:
            lines.append(
                f"  지연(중앙값): 게이트웨이 {item['gw_p95_median_ms']} ms (손실 {item['gw_loss_avg_pct']}%), "
                f"외부 {item['ext_p95_median_ms']} ms (손실 {item['ext_loss_avg_pct']}%), "
                f"DNS {item['dns_median_ms']} ms"
            )
        if item["rssi_median_dbm"] is not None or item["nearby_ap_median"] is not None:
            lines.append(
                f"  무선(중앙값): 신호 {item['rssi_median_dbm']} dBm, 주변 AP {item['nearby_ap_median']}개"
            )
        if item["verdict_counts"]:
            counts_str = ", ".join(
                f"{label} {count}건" for label, count in item["verdict_counts"].items()
            )
            lines.append(f"  행별 분류: {counts_str}")
        if item["icmp_gateway_suspect_rows"] > 0:
            lines.append(
                f"  참고: 게이트웨이만 느리고 외부는 정상인 행이 {item['icmp_gateway_suspect_rows']}건 있다"
                "(게이트웨이 ICMP 응답 지연 의심으로 판정 제외)."
            )

    lines.append("")
    lines.append(f"[주의] {result['limitation']}")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    """명령줄 인자 파서를 만든다."""
    parser = argparse.ArgumentParser(
        description="도서관 와이파이 측정 CSV 판정 스크립트 (표준 라이브러리 전용)"
    )
    parser.add_argument("csv_path", type=Path, help="측정 데이터가 들어 있는 CSV 파일 경로")
    parser.add_argument(
        "--min-samples",
        type=int,
        default=DEFAULT_MIN_SAMPLES,
        help=f"시기별 판정에 필요한 최소 유효 표본 수 (기본값: {DEFAULT_MIN_SAMPLES})",
    )
    parser.add_argument(
        "--seat",
        default=None,
        help="특정 자리 라벨만 골라서 판정할 때 지정",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="결과를 JSON 형식으로 출력한다",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 진입점."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.min_samples < 1:
        parser.error("--min-samples는 1 이상이어야 한다.")
    if not args.csv_path.exists():
        print(f"CSV 파일을 찾을 수 없다: {args.csv_path}", file=sys.stderr)
        return 1

    rows = load_csv_rows(args.csv_path, seat=args.seat)
    result = diagnose_dataset(rows, min_samples=args.min_samples)

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
