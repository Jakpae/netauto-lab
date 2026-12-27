"""probe/plot.py 단위 시험."""

from __future__ import annotations

import csv
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

matplotlib = pytest.importorskip("matplotlib")

from probe import measure, plot


def test_font_fallback_when_no_korean_font() -> None:
    lang, font = plot.configure_font_and_language(lang="auto", available_fonts={"DejaVu Sans"})
    assert lang == "en"
    assert font == "DejaVu Sans"

    lang_forced, font_forced = plot.configure_font_and_language(
        lang="ko", available_fonts={"DejaVu Sans"}
    )
    assert lang_forced == "en"
    assert font_forced == "DejaVu Sans"


def test_font_selects_korean_when_available() -> None:
    lang, font = plot.configure_font_and_language(
        lang="auto", available_fonts={"DejaVu Sans", "NanumGothic"}
    )
    assert lang == "ko"
    assert font == "NanumGothic"


def test_generate_plots_from_virtual_sample_no_korean_font(tmp_path: Path) -> None:
    sample_path = Path(__file__).resolve().parents[1] / "examples" / "virtual_sample.csv"
    cmp_path, hourly_path, used_lang = plot.generate_plots(
        sample_path,
        tmp_path,
        lang="auto",
        title_note="가상 데이터",
        available_fonts={"DejaVu Sans"},
    )
    assert used_lang == "en"
    assert cmp_path.exists() and cmp_path.stat().st_size > 1000
    assert hourly_path.exists() and hourly_path.stat().st_size > 1000
    # PNG 시그니처를 확인한다.
    assert cmp_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert hourly_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_generate_plots_rejects_only_logged_out_rows(tmp_path: Path) -> None:
    csv_path = tmp_path / "only_logged_out.csv"
    csv_path.write_text(
        "timestamp,period,seat,portal_status,gw_ping_p95_ms,ext_ping_p95_ms\n"
        "2026-01-10T10:00:00+09:00,vacation,seat-a,login_required,5.0,15.0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        plot.generate_plots(csv_path, tmp_path / "out", available_fonts={"DejaVu Sans"})


def test_generate_plots_reads_legacy_05_congestion_csv(tmp_path: Path) -> None:
    # 와이파이 혼잡 열이 없던 때의 CSV처럼 새 열을 뺀다.
    lab_csv = Path(__file__).resolve().parents[2] / "labs" / "05-congestion" / "results" / "run-1" / "probe.csv"
    old_csv = tmp_path / "legacy.csv"
    with lab_csv.open(encoding="utf-8", newline="") as src, old_csv.open("w", encoding="utf-8", newline="") as dst:
        reader = csv.DictReader(src)
        columns = [name for name in reader.fieldnames if name not in measure.NEW_CSV_COLUMNS]
        writer = csv.DictWriter(dst, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(reader)
    cmp_path, hourly_path, _ = plot.generate_plots(
        old_csv,
        tmp_path,
        lang="auto",
        available_fonts={"DejaVu Sans"},
    )
    assert cmp_path.exists() and cmp_path.stat().st_size > 1000
    assert hourly_path.exists() and hourly_path.stat().st_size > 1000
