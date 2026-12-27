#!/usr/bin/env python3
"""랩의 ping.csv와 summary.json으로 지연과 처리량 그래프를 만든다."""

import argparse
import csv
import json
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt


STYLES = {
    "normal": ("Idle", "#267490"),
    "wifi": ("Access link", "#ad6e1e"),
    "congested": ("Congested", "#b1433b"),
    "qos": ("Congested + FQ-CoDel", "#14755b"),
    "tcp": ("Congested TCP", "#b1433b"),
    "tcp_qos": ("TCP + FQ-CoDel", "#14755b"),
}


def read_runs(paths, states):
    replies = {state: [] for state in states}
    summaries = []
    for path in paths:
        with (path / "ping.csv").open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["state"] in replies and row["rtt_ms"]:
                    replies[row["state"]].append(float(row["rtt_ms"]))
        summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
        summaries.append(summary)
    return replies, summaries


def draw(paths, output, traffic):
    tcp = traffic == "tcp"
    states = ("tcp", "tcp_qos") if tcp else ("congested", "qos")
    distribution = ("normal", *states) if tcp else ("normal", "wifi", *states)
    replies, runs = read_runs(paths, distribution)
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": "#192733",
        "axes.labelcolor": "#192733",
        "axes.edgecolor": "#9dacb6",
        "xtick.color": "#344a5a",
        "ytick.color": "#344a5a",
    })
    fig = plt.figure(figsize=(12, 6.4), facecolor="#f5f8fa", layout="constrained")
    grid = fig.add_gridspec(2, 2, width_ratios=[1.55, 1])
    dist = fig.add_subplot(grid[:, 0])
    latency = fig.add_subplot(grid[0, 1])
    rate = fig.add_subplot(grid[1, 1])
    title = "Queueing delay with parallel TCP flows" if tcp else "Queueing delay in the Containerlab network"
    fig.suptitle(title, fontsize=19, fontweight="bold")

    settings = runs[0]
    dist.set_title(f"h1 to h4 ping replies across {len(runs)} independent runs", loc="left")
    dist.set_xlabel("Round-trip time (ms, logarithmic scale)")
    dist.set_ylabel("Share of replies (%)")
    dist.set_xscale("log")
    dist.set_ylim(0, 103)
    dist.axhline(95, linestyle=":", color="#82949f")
    dist.text(0.015, 95, "95%", ha="left", va="bottom",
              transform=dist.get_yaxis_transform(), color="#546c7c")
    dist.grid(axis="both", alpha=0.2)
    for state in distribution:
        label, color = STYLES[state]
        values = sorted(replies[state])
        percentages = [100 * i / len(values) for i in range(1, len(values) + 1)]
        if state == "wifi":
            label += (f" ({settings['access_delay_ms']} +/- {settings['access_jitter_ms']} ms,"
                      f" {settings['access_loss_pct']}% loss)")
        dist.step(values, percentages, where="post", label=label, color=color, linewidth=2)
    dist.legend(loc="lower left", bbox_to_anchor=(0.58 if tcp else 0.30, 0.02), frameon=False)

    latency.set_title("RTT under load", loc="left")
    latency.set_ylabel("RTT (ms)")
    latency.set_yscale("log")
    latency.set_xticks([0, 1], ["Median RTT", "p95 RTT"])
    latency.grid(axis="y", alpha=0.2)
    for offset, state in zip((-0.12, 0.12), states):
        _, color = STYLES[state]
        for col, metric in enumerate(("median_ms", "p95_ms")):
            values = [run["states"][state][metric] for run in runs]
            latency.scatter([col + offset] * len(values), values, color=color, s=25, alpha=0.60)
            center = median(values)
            latency.scatter(col + offset, center, color=color, marker="_", s=135)
            latency.annotate(f"{center:.3g}", (col + offset, center),
                             xytext=(10, 0) if tcp else (0, -14), textcoords="offset points",
                             ha="left" if tcp else "center", va="center" if tcp else "baseline", color=color)
    latency.margins(x=0.28, y=0.32)

    link_mbit = settings["capacity_mbit_s"]
    rate.set_title(f"Received {traffic.upper()} throughput", loc="left")
    rate.set_ylabel("Mbit/s")
    rate.set_xticks([0, 1], ["Congested", "With FQ-CoDel"])
    rate.axhline(link_mbit, linestyle=":", color="#82949f", label=f"{link_mbit} Mbit/s link rate")
    rate.set_ylim(0, link_mbit * 1.17)
    rate.set_xlim(-0.46, 1.46)
    rate.grid(axis="y", alpha=0.2)
    for run in runs:
        rates = [run["states"][state]["received_mbit_s"] for state in states]
        rate.plot((0, 1), rates, color="#a5b4bc", alpha=0.7)
        rate.scatter((0, 1), rates, color=[STYLES[state][1] for state in states], s=24, zorder=3)
    for col, state in enumerate(states):
        center = median(run["states"][state]["received_mbit_s"] for run in runs)
        rate.annotate(f"{center:.2f}", (col, center), xytext=(0, -16),
                      textcoords="offset points", ha="center", color=STYLES[state][1])
    rate.legend(loc="lower left", frameon=False)
    sampling = (f"{settings['tcp_ping_count']} pings per loaded state"
                if tcp else f"{settings['ping_count']} pings/state/run")
    load = (f"{settings['tcp_streams']} parallel reverse TCP flows"
            if tcp else f"{settings['offered_mbit_s']} Mbit/s reverse UDP load")
    fig.supxlabel(
        f"Lab simulation  |  {sampling}, "
        f"{settings['ping_interval_seconds'] * 1000:.0f} ms apart  |  {load}  |  "
        "Right: dots are runs, labels are medians",
        fontsize=9, color="#344a5a",
    )
    fig.savefig(output, dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--traffic", choices=("udp", "tcp"), default="udp")
    args = parser.parse_args()
    draw(args.runs, args.output, args.traffic)


if __name__ == "__main__":
    main()
