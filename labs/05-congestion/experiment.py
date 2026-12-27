#!/usr/bin/env python3
"""Containerlab 안에서 지연과 혼잡을 만들고 구간별 ping을 잰다."""

import argparse
from contextlib import contextmanager, nullcontext
import csv
import json
from pathlib import Path
import re
import signal
import statistics
import subprocess
import tempfile
import time
from uuid import uuid4


GATEWAY = "10.10.10.1"
CLIENT = "10.10.10.11"
SERVER = "10.200.0.14"
PORTAL = f"http://{SERVER}:8080/generate_204"
ACCESS_DELAY_MS = 45
ACCESS_JITTER_MS = 8
ACCESS_LOSS_PCT = 5
CAPACITY_MBIT = 20
OFFERED_MBIT = 40
LOAD_SECONDS = 24
ROWS_PER_STATE = 3
PROBE_PING_COUNT = 5
PING_COUNT = 120
PING_INTERVAL = 0.1
TCP_STREAMS = 16
UDP_STATES = ("normal", "wifi", "congested", "qos")
TCP_STATES = ("tcp", "tcp_qos")


def command(node, *args):
    return ["docker", "exec", "-e", "LC_ALL=C", "-e", f"no_proxy={SERVER}",
            f"clab-congestion-{node}", *args]


def run(node, *args, timeout=10):
    result = subprocess.run(command(node, *args), capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{node} {' '.join(args)}: {detail} ({result.returncode})")
    return result.stdout


def wait_until(label, check, seconds):
    deadline = time.monotonic() + seconds
    last_error = ""
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except RuntimeError as error:
            last_error = f"\n{error}"
        time.sleep(1)
    raise RuntimeError(f"시간 안에 확인하지 못했다: {label}{last_error}")


def primary_path():
    out = run("r1", "ip", "-4", "route", "get", SERVER)
    back = run("r3", "ip", "-4", "route", "get", CLIENT)
    if "via 10.0.12.2 dev eth1" not in out or "via 10.0.23.1 dev eth2" not in back:
        return False
    run("h1", "ping", "-n", "-c", "1", "-W", "1", SERVER)
    return True


def root_queue(node, dev):
    queues = json.loads(run(node, "tc", "-j", "qdisc", "show", "dev", dev))
    return next((queue for queue in queues if queue.get("root")), {})


@contextmanager
def queue(node, dev, *options, child=()):
    if root_queue(node, dev).get("kind") not in (None, "noqueue"):
        raise RuntimeError(f"{node}:{dev}에 이미 큐가 설정돼 있다.")

    # 이 실험이 붙인 핸들만 지워 veth의 기본 큐를 되돌린다.
    try:
        run(node, "tc", "qdisc", "add", "dev", dev, "root", "handle", "1:", *options)
        if child:
            run(node, "tc", "qdisc", "replace", "dev", dev, "parent", "1:1",
                "handle", "10:", *child)
        yield
    finally:
        if root_queue(node, dev).get("handle") == "1:":
            run(node, "tc", "qdisc", "del", "dev", dev, "root")


@contextmanager
def background(node, work, *args):
    pid_file = f"{work}/{uuid4().hex}.pid"
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        process = None
        try:
            # 호스트 신호를 Docker CLI에 전달하지 않고, 컨테이너 안에서 직접 정리한다.
            process = subprocess.Popen(
                command(node, "sh", "-c",
                        'echo "$$" > "$1" || exit; [ ! -e "$1.stop" ] || exit; shift; exec "$@"',
                        "sh", pid_file, *args),
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            yield process, log
        finally:
            if process is None or process.poll() is None:
                try:
                    # PID가 아직 기록되지 않았다면 프로세스가 뒤늦게 시작하지 않게 한다.
                    run(node, "sh", "-c",
                        ': > "$1.stop"; '
                        'if [ -s "$1" ]; then kill -TERM "$(cat "$1")" 2>/dev/null || true; fi',
                        "sh", pid_file)
                    if process is not None:
                        process.wait(timeout=4)
                finally:
                    if process is not None and process.poll() is None:
                        process.kill()
                        process.wait()


def read_job(job, acceptable=(0,), timeout=30):
    process, log = job
    status = process.wait(timeout=timeout)
    log.seek(0)
    output = log.read()
    if status not in acceptable:
        raise RuntimeError(f"백그라운드 명령 종료 코드 {status}\n{output.strip()}")
    return output


def sample_ping(output, ping_count):
    sent = re.search(r"(\d+) packets transmitted", output)
    if sent is None or int(sent[1]) != ping_count:
        raise RuntimeError(f"ping {ping_count}회를 모두 보내지 못했다.\n{output.strip()}")
    by_sequence = {
        int(seq): float(rtt)
        for seq, rtt in re.findall(r"icmp_seq=(\d+)[^\n]*?time[=<]([\d.]+) ms", output)
    }
    return [by_sequence.get(seq) for seq in range(1, ping_count + 1)]


def measure(work, period, probe_csv, *, ping_count=PING_COUNT, probe_count=PROBE_PING_COUNT):
    ping_args = ("ping", "-n", "-i", str(PING_INTERVAL), "-c", str(ping_count), "-W", "1", SERVER)
    probe_args = (
        "python3", "/probe/measure.py", "--gateway", GATEWAY, "--external-host", SERVER,
        "--dns-host", SERVER, "--portal-url", PORTAL, "--period", period,
        "--seat", "containerlab-h1", "--ping-count", str(probe_count),
        "--ping-timeout", "1", "--output", probe_csv,
    )
    with background("h1", work, *ping_args) as ping:
        for _ in range(ROWS_PER_STATE):
            with background("h1", work, *probe_args) as probe:
                print(read_job(probe, timeout=18).strip(), flush=True)
        return sample_ping(read_job(ping, acceptable=(0, 1), timeout=5), ping_count)


def congested(work, probe_csv, *, tcp, fair, quick):
    # TBF는 두 경우 모두 같은 속도를 제한한다. -R로 r3의 eth2 방향을 채운다.
    load_seconds = 14 if tcp and quick else LOAD_SECONDS
    if tcp:
        traffic = ("-P", str(TCP_STREAMS))
    else:
        traffic = ("-u", "-l", "1200", "-b", f"{OFFERED_MBIT}M")
    child = ("fq_codel", "limit", "400") if fair else ()
    if tcp and fair:
        # TBF는 패킷 바이트, FQ-CoDel은 커널 버퍼 사용량을 셈한다.
        child += ("memory_limit", "500kb")

    with queue("r3", "eth2", "tbf", "rate", f"{CAPACITY_MBIT}mbit",
               "burst", "32kb", "limit", "500kb", child=child):
        with background("h1", work, "iperf3", "-c", SERVER, "-R", *traffic,
                        "-t", str(load_seconds), "-J") as load:
            time.sleep(2)
            if load[0].poll() is not None:
                read_job(load, timeout=1)
                raise RuntimeError("iperf3 부하가 측정 시작 전에 끝났다.")
            samples = measure(work, "exam", probe_csv,
                              ping_count=60 if tcp and quick else PING_COUNT,
                              probe_count=3 if tcp and quick else PROBE_PING_COUNT)
            if load[0].poll() is not None:
                read_job(load, timeout=1)
                raise RuntimeError("iperf3 부하가 ping과 probe 측정 도중에 끝났다.")
            info = json.loads(read_job(load, timeout=load_seconds))
    if "error" in info:
        raise RuntimeError(info["error"])
    end = info["end"]
    received = end["sum_received"]
    throughput = {"received_mbit_s": received["bits_per_second"] / 1e6}
    if tcp:
        rates = [stream["receiver"]["bits_per_second"] / 1e6 for stream in end["streams"]]
        if len(rates) != TCP_STREAMS or not all(rate >= 0 for rate in rates) or not any(rates):
            raise RuntimeError("공정성 계산에 필요한 TCP 흐름별 수신량이 없다.")
        # Jain 지수는 흐름별 처리량이 같으면 1이다.
        throughput["stream_mbit_s"] = rates
        throughput["jain_fairness"] = sum(rates) ** 2 / (len(rates) * sum(rate ** 2 for rate in rates))
    else:
        throughput["offered_mbit_s"] = end["sum_sent"]["bits_per_second"] / 1e6
        throughput["udp_loss_pct"] = received["lost_percent"]
    return samples, throughput


def record(output, state, samples, throughput):
    ping_csv = output / "ping.csv"
    add_header = not ping_csv.exists()
    with ping_csv.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        if add_header:
            writer.writerow(("source", "state", "icmp_seq", "rtt_ms"))
        writer.writerows(("containerlab", state, seq, rtt) for seq, rtt in enumerate(samples, 1))
    replies = [sample for sample in samples if sample is not None]
    if len(replies) < 2:
        raise RuntimeError(f"{state}: 응답이 부족해 p95를 계산하지 못했다.")
    return {
        "ping_replies": len(replies),
        "ping_loss_pct": 100 * (len(samples) - len(replies)) / len(samples),
        "median_ms": statistics.median(replies),
        "p95_ms": statistics.quantiles(replies, n=100, method="inclusive")[94],
        **throughput,
    }


def diagnose(work, output, name, *, baseline=False):
    path = f"{work}/probe{name}.csv"
    if baseline:
        combined = f"{work}/diagnosis{name}.csv"
        # 같은 평소 행에 비교할 부하 상태의 행만 붙인다.
        run("h1", "sh", "-ec", 'cat "$1" > "$3"; tail -n +2 "$2" >> "$3"',
            "sh", f"{work}/baseline.csv", path, combined)
        path = combined
    diagnosis = run("h1", "python3", "/probe/diagnose.py", path,
                    "--min-samples", str(ROWS_PER_STATE), "--json")
    (output / f"diagnosis{name}.json").write_text(diagnosis, encoding="utf-8")
    return json.loads(diagnosis)


def experiment(output, workload, quick):
    wait_until("h1 ↔ h4의 r2–r3 주 경로", primary_path, 35)
    work = f"/tmp/congestion-{uuid4().hex}"
    states = UDP_STATES if workload != "tcp" else ("normal",)
    suffixes = ("-qos",) if workload != "tcp" else ()
    if workload != "udp":
        states += TCP_STATES
        suffixes += ("-tcp", "-tcp-qos")
    stats = {}
    try:
        for node in ("h1", "h4"):
            run(node, "mkdir", "-m", "700", work)
        with background("h4", work, "timeout", "215s", "python3", "/portal.py"), \
             background("h4", work, "timeout", "215s", "iperf3", "-s", "-B", SERVER):
            wait_until("h4의 HTTP 204와 iperf3 서버",
                       lambda: "204" in run("h1", "curl", "-fsS", "-o", "/dev/null", "-w",
                                            "%{http_code}", "--max-time", "2", PORTAL)
                       and ":5201" in run("h4", "ss", "-ltn"), 10)
            for state in states:
                print(f"\n[{state}]", flush=True)
                suffix = "" if state in ("normal", "wifi", "congested") else f"-{state.replace('_', '-')}"
                probe_csv = f"{work}/probe{suffix}.csv"
                if state in ("normal", "wifi"):
                    access = (
                        queue("h1", "eth1", "netem", "delay",
                              f"{ACCESS_DELAY_MS}ms", f"{ACCESS_JITTER_MS}ms",
                              "loss", f"{ACCESS_LOSS_PCT}%")
                        if state == "wifi" else nullcontext()
                    )
                    with access:
                        samples = measure(work, "vacation" if state == "normal" else "semester", probe_csv)
                    if state == "normal":
                        run("h1", "cp", probe_csv, f"{work}/baseline.csv")
                    throughput = {}
                else:
                    samples, throughput = congested(work, probe_csv, tcp=state in TCP_STATES,
                                                    fair=state.endswith("qos"), quick=quick)
                stats[state] = record(output, state, samples, throughput)
        diagnoses = {"": diagnose(work, output, "")}
        for suffix in suffixes:
            diagnoses[suffix] = diagnose(work, output, suffix, baseline=True)
    finally:
        # 판정이나 도중 측정이 실패해도 그때까지 모은 원본 CSV는 남긴다.
        try:
            for suffix in ("", *suffixes):
                name = f"probe{suffix}.csv"
                try:
                    data = run("h1", "cat", f"{work}/{name}")
                except RuntimeError:
                    continue
                (output / name).write_text(data, encoding="utf-8")
        finally:
            for node in ("h1", "h4"):
                run(node, "rm", "-rf", work)
    return stats, diagnoses


def check(stats, diagnoses):
    verdicts = {row["period"]: row["verdict"] for row in diagnoses[""]["periods"]}
    for suffix, diagnosis in diagnoses.items():
        if suffix:
            verdicts[suffix[1:]] = next(
                (row["verdict"] for row in diagnosis["periods"] if row["period"] == "exam"),
                "판정 없음",
            )
    checks = {"probe 평소": verdicts.get("vacation") == "정상"}
    if "tcp" in stats:
        # TCP 결과는 지연·공정성이 좋아지는 방향을 통과 조건으로 정하지 않는다.
        checks["TCP 16개 흐름 수신량과 probe 판정 확보"] = (
            all(stats[state]["received_mbit_s"] > 0 for state in TCP_STATES)
            and all(any(row["period"] == "exam" and row["status"] == "ok"
                        for row in diagnoses[suffix]["periods"])
                    for suffix in ("-tcp", "-tcp-qos"))
        )
    if "congested" not in stats:
        return verdicts, checks

    before, after = stats["congested"], stats["qos"]
    checks.update({
        "probe 와이파이": verdicts.get("semester") == "와이파이 구간",
        "probe 외부 혼잡": verdicts.get("exam") == "학교망·외부 회선",
        "probe UDP QoS": verdicts.get("qos") == "정상",
        "QoS 중앙값 30% 이상 감소": after["median_ms"] <= before["median_ms"] * 0.70,
        "QoS p95 30% 이상 감소": after["p95_ms"] <= before["p95_ms"] * 0.70,
        "QoS ping 응답 수 95% 이상 유지": after["ping_replies"] >= before["ping_replies"] * 0.95,
        "두 상태에서 iperf3가 같은 부하를 공급":
            all(state["offered_mbit_s"] >= OFFERED_MBIT * 0.90 for state in (before, after)),
        "두 상태에서 병목 용량의 75% 이상 수신":
            all(state["received_mbit_s"] >= CAPACITY_MBIT * 0.75 for state in (before, after)),
        "QoS 처리량 90% 이상 유지": after["received_mbit_s"] >= before["received_mbit_s"] * 0.90,
    })
    return verdicts, checks


def interrupt(signum, _frame):
    # 정리 중 같은 신호를 다시 받아도 큐와 프로세스는 끝까지 치운다.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise InterruptedError(f"신호 {signum} 수신으로 실험을 중단했다.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="결과를 저장할 새 폴더")
    parser.add_argument("--workload", choices=("all", "udp", "tcp"), default="all")
    parser.add_argument("--quick", action="store_true", help="TCP 부하 시간과 ping 횟수를 줄여 확인한다.")
    args = parser.parse_args()
    started = time.monotonic()
    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    try:
        if args.output_dir is None:
            output = Path(tempfile.mkdtemp(prefix="congestion-lab-"))
        else:
            output = args.output_dir
            output.mkdir(parents=True)
        print(f"Containerlab 실험 데이터 저장 위치: {output}", flush=True)
        stats, diagnoses = experiment(output, args.workload, args.quick)
        verdicts, checks = check(stats, diagnoses)
        summary = {
            "source": "Containerlab simulation",
            "seconds": round(time.monotonic() - started, 1),
            "ping_count": PING_COUNT,
            "ping_interval_seconds": PING_INTERVAL,
            "access_delay_ms": ACCESS_DELAY_MS,
            "access_jitter_ms": ACCESS_JITTER_MS,
            "access_loss_pct": ACCESS_LOSS_PCT,
            "capacity_mbit_s": CAPACITY_MBIT,
            "offered_mbit_s": OFFERED_MBIT,
            "tcp_streams": TCP_STREAMS,
            "tcp_load_seconds": 14 if args.quick else LOAD_SECONDS,
            "tcp_ping_count": 60 if args.quick else PING_COUNT,
            "states": stats,
            "probe_verdicts": verdicts,
            "checks": checks,
        }
        (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                            encoding="utf-8")
        for state, result in stats.items():
            print(f"{state}: 중앙값 {result['median_ms']:.3f} ms, p95 {result['p95_ms']:.3f} ms")
            if "jain_fairness" in result:
                print(f"  수신 {result['received_mbit_s']:.3f} Mbit/s, Jain {result['jain_fairness']:.3f}")
        for state, verdict in verdicts.items():
            print(f"probe {state}: {verdict}")
        for label, passed in checks.items():
            print(f"[{'통과' if passed else '실패'}] {label}")
        return 0 if all(checks.values()) else 1
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"[실패] {error}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
