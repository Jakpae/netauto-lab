#!/usr/bin/env python3
"""도서관 와이파이 측정 CSV를 읽어 구간별 원인을 판정하는 스크립트.

방학(vacation)의 로그인 상태(logged_in) 데이터 분포로 기준값을 정하고,
README의 판정 표에 따라 분류한다.

- login_required 행은 기준값 계산과 시기별 비교에서 제외한다.
- offline 행은 혼잡으로 포털 확인만 시간 초과된 장애를 놓치지 않도록 ping 결과로 판정한다.
  단, 게이트웨이 IP 자체를 못 찾은 행은 '연결 없음'으로 따로 집계해 보고한다.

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

# 경험적으로 정한 판정 상수 (README 표에도 같은 값을 적는다).
LATENCY_THRESHOLD_MULTIPLIER = 1.5
LATENCY_THRESHOLD_MIN_MARGIN_MS = 10.0
LOSS_THRESHOLD_MARGIN_PCT = 2.0
# 기본 ping 20회에서 1개 손실이 5%다. 한 개만 잃어도 바로 '느림'이 되지 않도록 하한을 5.0%로 둔다.
MIN_LOSS_THRESHOLD_PCT = 5.0
DNS_THRESHOLD_MULTIPLIER = 2.0
DNS_THRESHOLD_MIN_MARGIN_MS = 50.0
SPEED_THRESHOLD_P25_MULTIPLIER = 0.5
PERIOD_ABNORMAL_RATIO_THRESHOLD = 0.25

VERDICT_WIFI = "와이파이 구간"
VERDICT_UPSTREAM = "학교망·외부 회선"
VERDICT_DNS_PORTAL_THROTTLE = "DNS·로그인·속도 제한"
VERDICT_NORMAL = "정상"
VERDICT_EXCLUDED = "판정 제외"
VERDICT_NO_CONNECTION = "연결 없음"
VERDICT_PENDING = "표본 부족으로 판정 보류"

PERIOD_ORDER = ("vacation", "semester", "exam")

ICMP_LIMITATION_NOTICE = (
    "한계: 게이트웨이가 ICMP(ping) 응답의 우선순위를 낮추거나 제한하도록 설정돼 있으면, "
    "실제 와이파이가 정상이어도 게이트웨이 ping이 느리게 나와 와이파이 구간 문제처럼 보일 수 있다. "
    "가능하면 같은 구간의 유선 연결 측정값과 비교해 확인한다."
)


@dataclass(frozen=True)
class BaselineThresholds:
    """방학(vacation) 로그인 상태 데이터 분포에서 계산한 기준값."""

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
    # 중앙값 열이 없는 데이터면 None이고, 그때는 p95만 본다.
    gw_median_threshold_ms: float | None = None
    ext_median_threshold_ms: float | None = None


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
    judged_rows: int
    excluded_login_required: int
    no_connection_rows: int
    no_connection_ratio_pct: float
    excluded_other: int
    offline_diagnosed_rows: int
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
    channel_util_median_pct: float | None = None
    channel_util_count: int = 0
    ap_station_count_median: float | None = None
    ap_station_count_count: int = 0
    snr_median_db: float | None = None
    snr_count: int = 0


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


def is_login_required_row(row: dict[str, str]) -> bool:
    """캡티브 포털 로그인이 풀린(login_required) 행인지 확인한다."""
    return (row.get("portal_status") or "").strip() == "login_required"


def _distinct_values(rows: Sequence[dict[str, str]], column: str) -> list[str]:
    values = {(row.get(column) or "").strip() for row in rows}
    return sorted(v for v in values if v)


def detect_mixed_conditions(
    rows: Sequence[dict[str, str]],
    *,
    seat_selected: bool = False,
) -> tuple[list[str], list[str], list[str]]:
    """여러 자리(seat)나 운영체제(os)가 섞였는지 검사해 경고 문구를 만든다."""
    seats = _distinct_values(rows, "seat")
    oses = _distinct_values(rows, "os")
    warnings: list[str] = []

    if not seat_selected and len(seats) > 1:
        warnings.append(
            f"여러 자리({', '.join(seats)}) 데이터가 섞여 있다. "
            "조건이 다른 자리를 한 기준으로 비교하지 않도록 --seat 옵션으로 자리를 고르거나 "
            "아래 자리별 결과를 확인한다."
        )
    if len(oses) > 1:
        warnings.append(
            f"여러 운영체제({', '.join(oses)}) 데이터가 섞여 있다. "
            "OS마다 ping/무선 측정 방식이 다를 수 있으므로 같은 장비·OS끼리 비교한다."
        )
    power_saves = sorted({v.lower() for v in _distinct_values(rows, "wifi_power_save")})
    if "on" in power_saves and "off" in power_saves:
        warnings.append(
            "와이파이 절전(wifi_power_save) 상태가 on과 off로 섞여 있다. "
            "절전 모드가 켜져 있으면 ping이 실제보다 느리게 보여 비교가 왜곡될 수 있다."
        )
    elif "on" in power_saves:
        warnings.append(
            "와이파이 절전(wifi_power_save)이 on인 측정값이 포함되어 있다. "
            "절전 모드가 ping을 실제보다 느리게 보이게 해 비교가 왜곡될 수 있다."
        )
    return seats, oses, warnings


def _latency_threshold(values: Sequence[float]) -> float:
    """방학 분포의 95백분위에 여유 배수를 두되, 값이 매우 작을 때를 위해 중앙값 + 10ms를 하한으로 쓴다."""
    return max(
        compute_percentile(values, 95.0) * LATENCY_THRESHOLD_MULTIPLIER,
        statistics.median(values) + LATENCY_THRESHOLD_MIN_MARGIN_MS,
    )


def compute_baseline_from_vacation(
    rows: Sequence[dict[str, str]],
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> BaselineThresholds | None:
    """방학(vacation) 데이터 중 로그인 상태(logged_in) 행의 분포로 기준값을 계산한다.

    유효 표본이 min_samples보다 적으면 기준값을 만들지 않고 None을 돌려준다.
    """
    gw_latencies: list[float] = []
    ext_latencies: list[float] = []
    gw_medians: list[float] = []
    ext_medians: list[float] = []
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
        gw_median = _to_float(row.get("gw_ping_median_ms"))
        ext_median = _to_float(row.get("ext_ping_median_ms"))
        if gw_median is not None:
            gw_medians.append(gw_median)
        if ext_median is not None:
            ext_medians.append(ext_median)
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

    gw_threshold = _latency_threshold(gw_latencies)
    ext_threshold = _latency_threshold(ext_latencies)
    # 가끔 튀는 ping이 방학에도 있으면 p95 기준이 크게 올라가 계속 느린 상태를 놓친다.
    # 중앙값은 몇 번 튀어도 거의 변하지 않으므로 함께 본다.
    gw_median_threshold = _latency_threshold(gw_medians) if len(gw_medians) >= min_samples else None
    ext_median_threshold = _latency_threshold(ext_medians) if len(ext_medians) >= min_samples else None
    # 기본 ping 20회에서 1개 손실은 5.0%다. 우연한 손실 1개만으로 '느림' 판정이
    # 나지 않도록 하한을 5.0%로 두고 엄격 부등호(>)로 비교한다.
    gw_loss_threshold = max(gw_loss_95 + LOSS_THRESHOLD_MARGIN_PCT, MIN_LOSS_THRESHOLD_PCT)
    ext_loss_threshold = max(ext_loss_95 + LOSS_THRESHOLD_MARGIN_PCT, MIN_LOSS_THRESHOLD_PCT)

    dns_med: float | None = None
    dns_threshold: float | None = None
    if dns_values:
        dns_med = statistics.median(dns_values)
        dns_95 = compute_percentile(dns_values, 95.0)
        dns_threshold = max(
            dns_95 * DNS_THRESHOLD_MULTIPLIER,
            dns_med + DNS_THRESHOLD_MIN_MARGIN_MS,
        )

    speed_p25: float | None = None
    speed_threshold: float | None = None
    if speed_values:
        speed_p25 = compute_percentile(speed_values, 25.0)
        speed_threshold = speed_p25 * SPEED_THRESHOLD_P25_MULTIPLIER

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
        gw_median_threshold_ms=round(gw_median_threshold, 3) if gw_median_threshold is not None else None,
        ext_median_threshold_ms=round(ext_median_threshold, 3) if ext_median_threshold is not None else None,
    )


def _is_ping_slow(
    latency: float | None,
    median: float | None,
    loss: float | None,
    lat_thr: float,
    median_thr: float | None,
    loss_thr: float,
) -> bool:
    """단일 대상의 ping이 p95나 중앙값 기준보다 느리거나 손실이 큰지 판정한다."""
    if latency is not None and latency > lat_thr:
        return True
    if median is not None and median_thr is not None and median > median_thr:
        return True
    if loss is not None and loss > loss_thr:
        return True
    if latency is None and loss is not None and loss >= 100.0:
        return True
    return False


def classify_row(row: dict[str, str], baseline: BaselineThresholds) -> RowDiagnosis:
    """단일 측정 행을 README 표의 기준에 따라 분류한다."""
    ts = (row.get("timestamp") or "").strip()
    period = (row.get("period") or "").strip()
    portal = (row.get("portal_status") or "").strip()
    gateway_ip = (row.get("gateway_ip") or "").strip()

    if portal == "login_required":
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_EXCLUDED,
            reason="캡티브 포털 로그인 풀림",
        )

    if portal != "logged_in" and portal != "offline":
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_EXCLUDED,
            reason=f"포털 상태 미기록({portal or '빈값'})",
        )

    gw_lat = _row_gw_latency(row)
    ext_lat = _row_ext_latency(row)
    gw_loss = _to_float(row.get("gw_ping_loss_pct"))
    ext_loss = _to_float(row.get("ext_ping_loss_pct"))

    # 게이트웨이 자체를 못 찾은 경우 원인을 단정하지 않고 '연결 없음'으로 따로 센다.
    if portal == "offline" and not gateway_ip:
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_NO_CONNECTION,
            reason="게이트웨이 미탐지(연결 없음)",
        )

    has_gw = _has_ping_result(gw_lat, gw_loss)
    has_ext = _has_ping_result(ext_lat, ext_loss)
    if not has_gw or not has_ext:
        if portal == "offline":
            return RowDiagnosis(
                timestamp=ts,
                period=period,
                verdict=VERDICT_NO_CONNECTION,
                reason="오프라인 상태에서 ping 결과 누락(연결 없음)",
            )
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_EXCLUDED,
            reason="게이트웨이 또는 외부 ping 값 없음",
        )

    gw_slow = _is_ping_slow(
        gw_lat,
        _to_float(row.get("gw_ping_median_ms")),
        gw_loss,
        baseline.gw_p95_threshold_ms,
        baseline.gw_median_threshold_ms,
        baseline.gw_loss_threshold_pct,
    )
    ext_slow = _is_ping_slow(
        ext_lat,
        _to_float(row.get("ext_ping_median_ms")),
        ext_loss,
        baseline.ext_p95_threshold_ms,
        baseline.ext_median_threshold_ms,
        baseline.ext_loss_threshold_pct,
    )

    if gw_slow and ext_slow:
        reason = "게이트웨이 ping과 외부 ping이 모두 기준보다 느리거나 손실이 큼"
        if portal == "offline":
            reason += "(포털 확인 실패 동반)"
        return RowDiagnosis(timestamp=ts, period=period, verdict=VERDICT_WIFI, reason=reason)

    if not gw_slow and ext_slow:
        reason = "게이트웨이 ping은 정상이나 외부 ping이 기준보다 느리거나 손실이 큼"
        if portal == "offline":
            reason += "(포털 확인 실패 동반)"
        return RowDiagnosis(timestamp=ts, period=period, verdict=VERDICT_UPSTREAM, reason=reason)

    if gw_slow and not ext_slow:
        # 외부로 나가는 트래픽이 게이트웨이를 거쳐도 정상이라면 무선 구간이 아니라
        # 게이트웨이가 자신에게 오는 ICMP 응답만 늦추고 있을 가능성이 크다.
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_EXCLUDED,
            reason="게이트웨이 ping만 느리고 외부 ping은 정상(게이트웨이 ICMP 응답 지연 의심)",
        )

    # 두 ping은 정상인데 포털 확인만 실패했다면 DNS·포털·차단 문제로 본다.
    if portal == "offline":
        return RowDiagnosis(
            timestamp=ts,
            period=period,
            verdict=VERDICT_DNS_PORTAL_THROTTLE,
            reason="ping은 정상이나 포털 확인 실패(시간 초과 등)",
        )

    # logged_in이며 두 ping이 모두 정상인 경우: DNS 지연·실패 또는 다운로드 속도 저하 확인.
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
    # 전체 유효 판정 행의 25% 이상이 이상 판정이면 가장 빈번한 원인을 대표 판정으로 본다.
    if abnormal_total / judged_rows >= PERIOD_ABNORMAL_RATIO_THRESHOLD:
        return max(abnormal_labels, key=lambda label: verdict_counts.get(label, 0))
    return VERDICT_NORMAL


def _diagnose_single_group(
    rows: Sequence[dict[str, str]],
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> dict[str, Any]:
    """단일 조건 그룹(전체 또는 특정 자리)에 대해 기준값 계산과 판정을 수행한다."""
    total_rows = len(rows)
    login_required_rows = sum(1 for row in rows if is_login_required_row(row))
    no_conn_total_rows = sum(
        1
        for row in rows
        if (row.get("portal_status") or "").strip() == "offline"
        and not (row.get("gateway_ip") or "").strip()
    )
    vacation_valid_rows = sum(
        1
        for row in rows
        if (row.get("period") or "").strip() == "vacation"
        and is_logged_in_row(row)
        and _row_gw_latency(row) is not None
        and _row_ext_latency(row) is not None
    )

    baseline = compute_baseline_from_vacation(rows, min_samples=min_samples)

    found_periods = {(row.get("period") or "").strip() for row in rows}
    ordered_periods = [p for p in PERIOD_ORDER if p in found_periods]
    ordered_periods.extend(sorted(p for p in found_periods if p not in PERIOD_ORDER))

    if baseline is None:
        return {
            "status": "insufficient_samples",
            "message": (
                f"{VERDICT_PENDING}: 방학(vacation) 로그인 상태 유효 표본이 {vacation_valid_rows}건으로 "
                f"최소 기준({min_samples}건)보다 적다."
            ),
            "min_samples": min_samples,
            "total_rows": total_rows,
            "excluded_login_required": login_required_rows,
            "no_connection_rows": no_conn_total_rows,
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
        no_connection = 0
        excluded_other = 0
        offline_diagnosed = 0
        icmp_suspect = 0
        gw_lats: list[float] = []
        ext_lats: list[float] = []
        gw_losses: list[float] = []
        ext_losses: list[float] = []
        dns_vals: list[float] = []
        rssi_vals: list[float] = []
        ap_vals: list[float] = []
        channel_util_vals: list[float] = []
        ap_station_vals: list[float] = []
        snr_vals: list[float] = []

        for row in p_rows:
            portal = (row.get("portal_status") or "").strip()
            diag = classify_row(row, baseline)
            verdicts[diag.verdict] += 1

            if is_login_required_row(row):
                excluded_login += 1
                continue
            if diag.verdict == VERDICT_NO_CONNECTION:
                no_connection += 1
                continue
            if diag.verdict == VERDICT_EXCLUDED:
                excluded_other += 1
                if "ICMP" in diag.reason:
                    icmp_suspect += 1
                continue

            if portal == "offline":
                offline_diagnosed += 1

            gw_lat = _row_gw_latency(row)
            ext_lat = _row_ext_latency(row)
            gw_loss = _to_float(row.get("gw_ping_loss_pct"))
            ext_loss = _to_float(row.get("ext_ping_loss_pct"))
            dns_val = _to_float(row.get("dns_ms"))
            rssi_val = _to_float(row.get("rssi_dbm"))
            ap_val = _to_float(row.get("nearby_ap_count"))
            channel_util_val = _to_float(row.get("channel_util_pct"))
            ap_station_val = _to_float(row.get("ap_station_count"))
            snr_val = _to_float(row.get("snr_db"))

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
            if channel_util_val is not None:
                channel_util_vals.append(channel_util_val)
            if ap_station_val is not None:
                ap_station_vals.append(ap_station_val)
            if snr_val is not None:
                snr_vals.append(snr_val)

        judged_rows = len(p_rows) - excluded_login - no_connection - excluded_other
        total_in_period = len(p_rows)
        no_conn_ratio = round((no_connection / total_in_period) * 100.0, 2) if total_in_period else 0.0

        if judged_rows < min_samples:
            p_status = "insufficient_samples"
            p_verdict = VERDICT_PENDING
        else:
            p_status = "ok"
            p_verdict = _choose_period_verdict(verdicts, judged_rows)

        period_summaries.append(
            PeriodSummary(
                period=period or "(미지정)",
                total_rows=total_in_period,
                judged_rows=judged_rows,
                excluded_login_required=excluded_login,
                no_connection_rows=no_connection,
                no_connection_ratio_pct=no_conn_ratio,
                excluded_other=excluded_other,
                offline_diagnosed_rows=offline_diagnosed,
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
                channel_util_median_pct=_median_or_none(channel_util_vals),
                channel_util_count=len(channel_util_vals),
                ap_station_count_median=_median_or_none(ap_station_vals),
                ap_station_count_count=len(ap_station_vals),
                snr_median_db=_median_or_none(snr_vals),
                snr_count=len(snr_vals),
            )
        )

    return {
        "status": "ok",
        "message": "방학 로그인 상태 기준 분포로 판정을 마쳤다.",
        "min_samples": min_samples,
        "total_rows": total_rows,
        "excluded_login_required": login_required_rows,
        "no_connection_rows": no_conn_total_rows,
        "vacation_valid_rows": vacation_valid_rows,
        "baseline": asdict(baseline),
        "periods": [asdict(item) for item in period_summaries],
        "limitation": ICMP_LIMITATION_NOTICE,
    }


def diagnose_dataset(
    rows: Sequence[dict[str, str]],
    min_samples: int = DEFAULT_MIN_SAMPLES,
    *,
    seat_selected: bool = False,
) -> dict[str, Any]:
    """전체 CSV 데이터셋을 분석한다.

    여러 자리가 섞이고 --seat를 지정하지 않았으면 경고하고,
    자리별로 기준값을 따로 계산한 결과를 by_seat에 담는다.
    """
    seats, oses, warnings = detect_mixed_conditions(rows, seat_selected=seat_selected)
    result = _diagnose_single_group(rows, min_samples=min_samples)
    result["seats"] = seats
    result["oses"] = oses
    result["wifi_power_save_modes"] = sorted(
        {v.lower() for v in _distinct_values(rows, "wifi_power_save")}
    )
    result["warnings"] = warnings

    if not seat_selected and len(seats) > 1:
        by_seat: dict[str, dict[str, Any]] = {}
        for seat in seats:
            seat_rows = [row for row in rows if (row.get("seat") or "").strip() == seat]
            by_seat[seat] = _diagnose_single_group(seat_rows, min_samples=min_samples)
        result["by_seat"] = by_seat
    else:
        result["by_seat"] = {}

    return result


def _format_group_report(result: dict[str, Any], header: str | None = None) -> list[str]:
    """단일 그룹(전체 또는 특정 자리)의 판정 결과를 줄 목록으로 정리한다."""
    lines: list[str] = []
    if header:
        lines.append(header)
    lines.append(
        f"전체 행: {result['total_rows']}건 | "
        f"로그인 풀림 제외: {result['excluded_login_required']}건 | "
        f"연결 없음(게이트웨이 미탐지 등): {result['no_connection_rows']}건 | "
        f"최소 표본 기준: {result['min_samples']}건"
    )

    if result["status"] != "ok" or result["baseline"] is None:
        lines.append(result["message"])
        lines.append("방학(vacation) 기간의 로그인 상태 표본을 더 모은 뒤 다시 판정한다.")
        return lines

    base = result["baseline"]
    lines.append("")
    lines.append("[방학(vacation) 로그인 상태 기준값]")
    lines.append(f"- 유효 표본: {base['vacation_samples']}건")
    lines.append(
        f"- 게이트웨이 ping p95: 중앙값 {base['gw_p95_median_ms']} ms, "
        f"95백분위 {base['gw_p95_95th_ms']} ms -> 느림 기준 > {base['gw_p95_threshold_ms']} ms "
        f"(손실률 > {base['gw_loss_threshold_pct']}%)"
    )
    if base["gw_median_threshold_ms"] is not None:
        lines.append(f"- 게이트웨이 ping 중앙값: 느림 기준 > {base['gw_median_threshold_ms']} ms")
    lines.append(
        f"- 외부 ping p95: 중앙값 {base['ext_p95_median_ms']} ms, "
        f"95백분위 {base['ext_p95_95th_ms']} ms -> 느림 기준 > {base['ext_p95_threshold_ms']} ms "
        f"(손실률 > {base['ext_loss_threshold_pct']}%)"
    )
    if base["ext_median_threshold_ms"] is not None:
        lines.append(f"- 외부 ping 중앙값: 느림 기준 > {base['ext_median_threshold_ms']} ms")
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
            f"  표본: 전체 {item['total_rows']}건 / 판정 대상 {item['judged_rows']}건"
            f"(offline 포함 {item['offline_diagnosed_rows']}건) / "
            f"로그인 풀림 제외 {item['excluded_login_required']}건 / "
            f"연결 없음 {item['no_connection_rows']}건({item['no_connection_ratio_pct']}%) / "
            f"기타 제외 {item['excluded_other']}건"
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
        if (
            item["channel_util_count"] > 0
            or item["ap_station_count_count"] > 0
            or item["snr_count"] > 0
        ):
            lines.append(
                "  무선 혼잡 참고(중앙값, 판정 미반영): "
                f"채널 사용률 {item['channel_util_median_pct']}% (n={item['channel_util_count']}), "
                f"접속 기기 수 {item['ap_station_count_median']}대 (n={item['ap_station_count_count']}), "
                f"SNR {item['snr_median_db']} dB (n={item['snr_count']})"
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

    return lines


def format_report(result: dict[str, Any]) -> str:
    """분석 결과를 사람이 읽기 쉬운 한국어 보고서로 정리한다."""
    lines: list[str] = ["=== 도서관 와이파이 구간별 판정 결과 ==="]

    for warning in result.get("warnings", []):
        lines.append(f"[경고] {warning}")
    if result.get("warnings"):
        lines.append("")

    by_seat = result.get("by_seat") or {}
    if by_seat:
        lines.append("여러 자리가 섞여 있어 자리별로 기준값을 따로 계산해 보고한다.")
        for seat, seat_result in by_seat.items():
            lines.append("")
            lines.extend(_format_group_report(seat_result, header=f"--- 자리: {seat} ---"))
    else:
        lines.extend(_format_group_report(result))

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
    result = diagnose_dataset(
        rows,
        min_samples=args.min_samples,
        seat_selected=bool(args.seat),
    )

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
