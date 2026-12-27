#!/usr/bin/env python3
"""도서관 와이파이 측정 CSV로 비교 그래프 PNG를 만드는 스크립트.

1) 시기별 게이트웨이·외부 ping 비교 (period_comparison.png)
2) 시간대별 추이 그래프 (hourly_trend.png)

시스템에 한글 글꼴이 없으면 자동으로 영문 라벨(DejaVu Sans)로 전환해
글자가 네모(□)로 깨지지 않게 한다.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime
from pathlib import Path
import statistics
import sys
from typing import Sequence

import matplotlib

# 화면이 없는 라즈베리 파이나 리눅스 컨테이너에서도 PNG를 저장하도록 Agg 백엔드를 쓴다.
matplotlib.use("Agg")

from matplotlib import font_manager
import matplotlib.pyplot as plt

PREFERRED_KOREAN_FONTS = (
    "Malgun Gothic",
    "AppleGothic",
    "NanumGothic",
    "NanumBarunGothic",
    "Noto Sans CJK KR",
    "Noto Sans KR",
    "UnDotum",
)

PERIOD_ORDER = ("vacation", "semester", "exam")

LABELS = {
    "ko": {
        "period_names": {
            "vacation": "방학",
            "semester": "학기 중",
            "exam": "시험 기간",
        },
        "cmp_title": "시기별 게이트웨이 · 외부 Ping 비교",
        "cmp_ping_ylabel": "Ping p95 (ms)",
        "cmp_loss_ylabel": "평균 손실률 (%)",
        "gw": "게이트웨이",
        "ext": "외부",
        "gw_max": "게이트웨이 최대",
        "ext_max": "외부 최대",
        "hourly_title": "시간대별 Ping 추이 (중앙값)",
        "hourly_gw_title": "게이트웨이 Ping p95 (시간대별 중앙값)",
        "hourly_ext_title": "외부 Ping p95 (시간대별 중앙값)",
        "hour_xlabel": "시각 (시)",
        "ms_ylabel": "지연 시간 (ms)",
        "excluded_note": "로그인 풀림 {count}건 제외",
    },
    "en": {
        "period_names": {
            "vacation": "Vacation",
            "semester": "Semester",
            "exam": "Exam",
        },
        "cmp_title": "Gateway vs External Ping by Period",
        "cmp_ping_ylabel": "Ping p95 (ms)",
        "cmp_loss_ylabel": "Average Loss (%)",
        "gw": "Gateway",
        "ext": "External",
        "gw_max": "Gateway Max",
        "ext_max": "External Max",
        "hourly_title": "Hourly Ping Trend (Median)",
        "hourly_gw_title": "Gateway Ping p95 (Hourly Median)",
        "hourly_ext_title": "External Ping p95 (Hourly Median)",
        "hour_xlabel": "Hour of Day",
        "ms_ylabel": "Latency (ms)",
        "excluded_note": "Excluded login-required rows: {count}",
    },
}

PERIOD_COLORS = {
    "vacation": "#2B6CB0",
    "semester": "#D69E2E",
    "exam": "#C53030",
}


def find_korean_font(available_fonts: set[str] | None = None) -> str | None:
    """설치된 글꼴 목록에서 한글을 지원하는 글꼴 이름을 찾는다."""
    font_names = (
        available_fonts
        if available_fonts is not None
        else {entry.name for entry in font_manager.fontManager.ttflist}
    )
    for candidate in PREFERRED_KOREAN_FONTS:
        if candidate in font_names:
            return candidate
    return None


def configure_font_and_language(
    lang: str = "auto",
    available_fonts: set[str] | None = None,
) -> tuple[str, str]:
    """글꼴을 설정하고 사용할 언어('ko' 또는 'en')와 글꼴 이름을 돌려준다.

    한글 글꼴이 없는 환경에서는 글자 깨짐을 막기 위해 영문 라벨과 DejaVu Sans를 쓴다.
    """
    ko_font = find_korean_font(available_fonts=available_fonts)
    if lang == "en":
        chosen_lang = "en"
        chosen_font = "DejaVu Sans"
    elif lang == "ko":
        if ko_font:
            chosen_lang = "ko"
            chosen_font = ko_font
        else:
            # 한글 글꼴이 없으면 깨진 글자 대신 안전하게 영문으로 전환한다.
            chosen_lang = "en"
            chosen_font = "DejaVu Sans"
    else:
        if ko_font:
            chosen_lang = "ko"
            chosen_font = ko_font
        else:
            chosen_lang = "en"
            chosen_font = "DejaVu Sans"

    plt.rcParams["font.family"] = chosen_font
    plt.rcParams["axes.unicode_minus"] = False
    return chosen_lang, chosen_font


def _to_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _latency_value(row: dict[str, str], prefix: str) -> float | None:
    val = _to_float(row.get(f"{prefix}_ping_p95_ms"))
    if val is not None:
        return val
    return _to_float(row.get(f"{prefix}_ping_avg_ms"))


def _safe_note(note: str | None, lang: str) -> str:
    """영문 모드에서 한글 부제가 깨지지 않도록 ASCII 여부만 확인한다."""
    if not note:
        return ""
    if lang == "en" and not note.isascii():
        return "Virtual Sample Data" if "가상" in note else ""
    return note


def load_valid_rows(
    csv_path: Path,
    seat: str | None = None,
) -> tuple[list[dict[str, str]], int]:
    """CSV에서 로그인 풀림(login_required) 행만 제외하고 나머지를 반환한다.

    offline 행 중 ping 값이 있는 장애 행은 그래프에서 빠지지 않게 포함한다.
    """
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = [dict(row) for row in csv.DictReader(handle)]
    if seat:
        rows = [row for row in rows if (row.get("seat") or "").strip() == seat]

    valid: list[dict[str, str]] = []
    excluded = 0
    for row in rows:
        portal = (row.get("portal_status") or "").strip()
        if portal == "login_required":
            excluded += 1
        elif portal in ("logged_in", "offline"):
            valid.append(row)
        else:
            excluded += 1
    return valid, excluded


def _ordered_periods(rows: Sequence[dict[str, str]]) -> list[str]:
    present = {(row.get("period") or "").strip() or "unknown" for row in rows}
    ordered = [p for p in PERIOD_ORDER if p in present]
    ordered.extend(sorted(p for p in present if p not in PERIOD_ORDER))
    return ordered


def plot_period_comparison(
    rows: Sequence[dict[str, str]],
    output_path: Path,
    *,
    lang: str,
    excluded_count: int = 0,
    title_note: str | None = None,
) -> Path:
    """시기별 게이트웨이·외부 ping과 손실률 비교 그래프를 PNG로 저장한다."""
    text = LABELS[lang]
    periods = _ordered_periods(rows)
    if not periods:
        raise ValueError("그래프를 그릴 유효한 측정 데이터가 없다.")

    gw_medians: list[float] = []
    ext_medians: list[float] = []
    gw_maxes: list[float] = []
    ext_maxes: list[float] = []
    gw_losses: list[float] = []
    ext_losses: list[float] = []
    x_labels: list[str] = []

    for period in periods:
        p_rows = [r for r in rows if ((r.get("period") or "").strip() or "unknown") == period]
        gw_vals = [v for r in p_rows if (v := _latency_value(r, "gw")) is not None]
        ext_vals = [v for r in p_rows if (v := _latency_value(r, "ext")) is not None]
        gw_loss_vals = [v for r in p_rows if (v := _to_float(r.get("gw_ping_loss_pct"))) is not None]
        ext_loss_vals = [
            v for r in p_rows if (v := _to_float(r.get("ext_ping_loss_pct"))) is not None
        ]

        gw_medians.append(statistics.median(gw_vals) if gw_vals else 0.0)
        ext_medians.append(statistics.median(ext_vals) if ext_vals else 0.0)
        gw_maxes.append(max(gw_vals) if gw_vals else 0.0)
        ext_maxes.append(max(ext_vals) if ext_vals else 0.0)
        gw_losses.append(statistics.fmean(gw_loss_vals) if gw_loss_vals else 0.0)
        ext_losses.append(statistics.fmean(ext_loss_vals) if ext_loss_vals else 0.0)

        period_label = text["period_names"].get(period, period)
        x_labels.append(f"{period_label}\n(n={len(p_rows)})")

    fig, (ax_ping, ax_loss) = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    positions = list(range(len(periods)))
    width = 0.35

    gw_x = [p - width / 2 for p in positions]
    ext_x = [p + width / 2 for p in positions]

    ax_ping.bar(gw_x, gw_medians, width=width, color="#2B6CB0", label=text["gw"])
    ax_ping.bar(ext_x, ext_medians, width=width, color="#DD6B20", label=text["ext"])
    # 최대치를 점으로 함께 표시해 순간 스파이크도 확인하게 한다.
    ax_ping.scatter(gw_x, gw_maxes, color="#1A365D", marker="^", s=35, zorder=3, label=text["gw_max"])
    ax_ping.scatter(ext_x, ext_maxes, color="#7B341E", marker="^", s=35, zorder=3, label=text["ext_max"])
    ax_ping.set_ylabel(text["cmp_ping_ylabel"])
    ax_ping.grid(axis="y", linestyle="--", alpha=0.4)
    ax_ping.legend()

    ax_loss.bar(gw_x, gw_losses, width=width, color="#2B6CB0", label=text["gw"])
    ax_loss.bar(ext_x, ext_losses, width=width, color="#DD6B20", label=text["ext"])
    ax_loss.set_ylabel(text["cmp_loss_ylabel"])
    ax_loss.set_xticks(positions)
    ax_loss.set_xticklabels(x_labels)
    ax_loss.grid(axis="y", linestyle="--", alpha=0.4)

    note = _safe_note(title_note, lang)
    subtitle_parts = [text["excluded_note"].format(count=excluded_count)]
    if note:
        subtitle_parts.insert(0, note)
    fig.suptitle(f"{text['cmp_title']}\n({' | '.join(subtitle_parts)})", fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.92))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def plot_hourly_trend(
    rows: Sequence[dict[str, str]],
    output_path: Path,
    *,
    lang: str,
    excluded_count: int = 0,
    title_note: str | None = None,
) -> Path:
    """시간대별(0~23시) 게이트웨이·외부 ping 추이 그래프를 PNG로 저장한다."""
    text = LABELS[lang]
    periods = _ordered_periods(rows)
    if not periods:
        raise ValueError("그래프를 그릴 유효한 측정 데이터가 없다.")

    gw_by_period_hour: dict[str, dict[int, list[float]]] = {
        p: defaultdict(list) for p in periods
    }
    ext_by_period_hour: dict[str, dict[int, list[float]]] = {
        p: defaultdict(list) for p in periods
    }

    for row in rows:
        raw_ts = (row.get("timestamp") or "").strip()
        if not raw_ts:
            continue
        try:
            hour = datetime.fromisoformat(raw_ts).hour
        except ValueError:
            continue
        period = (row.get("period") or "").strip() or "unknown"
        gw_val = _latency_value(row, "gw")
        ext_val = _latency_value(row, "ext")
        if gw_val is not None:
            gw_by_period_hour[period][hour].append(gw_val)
        if ext_val is not None:
            ext_by_period_hour[period][hour].append(ext_val)

    fig, (ax_gw, ax_ext) = plt.subplots(2, 1, figsize=(10, 7), sharex=True)

    for period in periods:
        color = PERIOD_COLORS.get(period, "#4A5568")
        label = text["period_names"].get(period, period)

        gw_hours = sorted(gw_by_period_hour[period])
        if gw_hours:
            gw_y = [statistics.median(gw_by_period_hour[period][h]) for h in gw_hours]
            ax_gw.plot(gw_hours, gw_y, marker="o", linewidth=2, color=color, label=label)

        ext_hours = sorted(ext_by_period_hour[period])
        if ext_hours:
            ext_y = [statistics.median(ext_by_period_hour[period][h]) for h in ext_hours]
            ax_ext.plot(ext_hours, ext_y, marker="o", linewidth=2, color=color, label=label)

    ax_gw.set_title(text["hourly_gw_title"], fontsize=10)
    ax_gw.set_ylabel(text["ms_ylabel"])
    ax_gw.grid(True, linestyle="--", alpha=0.4)
    if ax_gw.get_legend_handles_labels()[0]:
        ax_gw.legend()

    ax_ext.set_title(text["hourly_ext_title"], fontsize=10)
    ax_ext.set_ylabel(text["ms_ylabel"])
    ax_ext.set_xlabel(text["hour_xlabel"])
    ax_ext.set_xticks(list(range(0, 24, 2)))
    ax_ext.set_xlim(-0.5, 23.5)
    ax_ext.grid(True, linestyle="--", alpha=0.4)
    if ax_ext.get_legend_handles_labels()[0]:
        ax_ext.legend()

    note = _safe_note(title_note, lang)
    subtitle_parts = [text["excluded_note"].format(count=excluded_count)]
    if note:
        subtitle_parts.insert(0, note)
    fig.suptitle(f"{text['hourly_title']}\n({' | '.join(subtitle_parts)})", fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.92))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def generate_plots(
    csv_path: Path,
    output_dir: Path,
    *,
    seat: str | None = None,
    lang: str = "auto",
    title_note: str | None = None,
    available_fonts: set[str] | None = None,
) -> tuple[Path, Path, str]:
    """두 종류의 PNG 그래프를 만들고 파일 경로와 실제 사용 언어를 돌려준다."""
    chosen_lang, _ = configure_font_and_language(lang=lang, available_fonts=available_fonts)
    rows, excluded = load_valid_rows(csv_path, seat=seat)
    if not rows:
        raise ValueError("로그인 상태(logged_in) 또는 장애(offline) 유효 행이 없어 그래프를 만들 수 없다.")

    cmp_path = plot_period_comparison(
        rows,
        output_dir / "period_comparison.png",
        lang=chosen_lang,
        excluded_count=excluded,
        title_note=title_note,
    )
    hourly_path = plot_hourly_trend(
        rows,
        output_dir / "hourly_trend.png",
        lang=chosen_lang,
        excluded_count=excluded,
        title_note=title_note,
    )
    return cmp_path, hourly_path, chosen_lang


def build_arg_parser() -> argparse.ArgumentParser:
    """명령줄 인자 파서를 만든다."""
    parser = argparse.ArgumentParser(
        description="도서관 와이파이 측정 CSV로 비교 그래프 PNG를 생성한다 (matplotlib 사용)"
    )
    parser.add_argument("csv_path", type=Path, help="측정 데이터가 들어 있는 CSV 파일 경로")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("probe/output"),
        help="PNG 파일을 저장할 폴더 (기본값: probe/output)",
    )
    parser.add_argument(
        "--seat",
        default=None,
        help="특정 자리 라벨만 골라서 그릴 때 지정",
    )
    parser.add_argument(
        "--lang",
        choices=("auto", "ko", "en"),
        default="auto",
        help="라벨 언어 (auto: 한글 글꼴이 있으면 한국어, 없으면 영문으로 자동 전환)",
    )
    parser.add_argument(
        "--title-note",
        default=None,
        help="제목 아래에 붙일 보조 문구 (예: 가상 데이터)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 진입점."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.csv_path.exists():
        print(f"CSV 파일을 찾을 수 없다: {args.csv_path}", file=sys.stderr)
        return 1

    try:
        cmp_path, hourly_path, used_lang = generate_plots(
            args.csv_path,
            args.output_dir,
            seat=args.seat,
            lang=args.lang,
            title_note=args.title_note,
        )
    except ValueError as err:
        print(str(err), file=sys.stderr)
        return 1

    print(f"생성 완료 ({used_lang}): {cmp_path}")
    print(f"생성 완료 ({used_lang}): {hourly_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
