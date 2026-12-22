"""The M7 latency sweep (plan Task 8, D9). Synthetic data, measured on one laptop.

For each setting of the reorder grace, the commit interval, the main consumer's fetch.max.wait.ms
and the reorder tick, this empties Kafka and the scorer's state and starts the stack with a compose
override under bench/tmp/ (make kafka-reset up), checks that the scorer runs with that setting,
measures the 6-partition feature mismatch on the 50,000-payment slice (measure-m4.py partitions,
which needs empty state), and runs rg-load's sweep profile on one dev world. It writes
bench/results/<date>-<commit7>-latency-sweep.json and leaves the stack on its default settings,
even after a failure.

Run it plugged in and idle: caffeinate -i uv run python scripts/latency-sweep.py
--settings A,G,H,I,J runs only the named settings; F runs only when named (or by default).
--smoke runs one non-default setting, or those --settings names, with a 20 s load run, on battery
too, writing only under bench/tmp/. Its numbers are never logged.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

from rg_sim import bench
from rg_sim.hwinfo import hwinfo, power_source

REPO = bench.REPO
BOOTSTRAP = "127.0.0.1:9094"
SCORER = f"{os.environ.get('COMPOSE_PROJECT_NAME', 'railguard')}-scorer-1"
SLICE = Path("java/scorer/build/fixtures/slice-50k")  # make parity exports it
SLICE_RATE = 1000  # spec 9.7's rate; the mismatch limit has to hold at it
SEED = 20270105  # the sweep world; the parity fixture's world is dev.yaml's 20270104
WORLD = Path(f"data/runs/sweep-{SEED}")
# The slice runs from sim-day 15 into day 17. Starting the load after it keeps event time moving
# forward (plan D4) instead of sending every account's state 14 days back.
FROM_DAY = 18
LIMIT = 0.001  # ADR-010: the 6-partition mismatch stays under 0.1%


class Knobs(NamedTuple):
    """One setting, in milliseconds. fetch is the main consumer's fetch.max.wait.ms."""

    grace: int
    commit: int
    fetch: int = 500
    tick: int = 10


# F, the best of B to D at a 50 ms fetch wait, is derived once the others are measured.
SETTINGS = {
    "A": Knobs(100, 10),
    "B": Knobs(50, 10),
    "C": Knobs(30, 10),
    "D": Knobs(20, 10),
    "E": Knobs(0, 10),  # grace 0 bypasses the reorder buffer: no wait at all
    # The commit interval below 10 ms, and a grace between 50 and 100 ms (D9).
    "G": Knobs(50, 5),
    "H": Knobs(30, 5),
    "I": Knobs(50, 2),
    "J": Knobs(75, 10),
    # Since the hops report their progress (ADR-018), the tick and the commit set the wait.
    "K": Knobs(100, 10, tick=5),
    "L": Knobs(100, 5, tick=5),
    "M": Knobs(100, 5, tick=2),
}
# Every knob off its default, so the check proves each override.
SMOKE = {"smoke": Knobs(30, 20, 50, 20)}


def make(*targets: str, override: Path | None = None) -> None:
    """make targets, with the override layered on the Makefile's own compose command."""
    args = ["make"]
    if override is not None:
        base = re.search(r"^COMPOSE = (.+)$", (REPO / "Makefile").read_text(), re.M)
        assert base is not None, "the Makefile no longer defines COMPOSE"
        args.append(f"COMPOSE={base.group(1)} -f {override}")
    subprocess.run([*args, *targets], cwd=REPO, check=True)


def override_file(path: Path, knobs: Knobs) -> Path:
    env = {
        "SCORER_REORDER_GRACEMS": str(knobs.grace),
        "SCORER_REORDER_TICKMS": str(knobs.tick),
        "SCORER_STREAMS_COMMITINTERVALMS": str(knobs.commit),
        "SCORER_STREAMS_FETCHMAXWAITMS": str(knobs.fetch),
    }
    path.write_text(json.dumps({"services": {"scorer": {"environment": env}}}, indent=2) + "\n")
    return path


def kafka_client_settings(logs: str) -> tuple[set[int], set[int]]:
    """commit.interval.ms from Kafka Streams' config dump, and fetch.max.wait.ms from each stream
    thread's main consumer, as the scorer's JSON log lines print them."""
    commits: set[int] = set()
    fetches: set[int] = set()
    for line in logs.splitlines():
        if not line.startswith("{"):
            continue
        message = json.loads(line).get("message", "")
        if message.startswith("StreamsConfig values"):
            commits |= {
                int(v) for v in re.findall(r"^\tcommit\.interval\.ms = (\d+)$", message, re.M)
            }
        if re.search(r"^\tclient\.id = \S+-StreamThread-\d+-consumer$", message, re.M):
            fetches |= {
                int(v) for v in re.findall(r"^\tfetch\.max\.wait\.ms = (\d+)$", message, re.M)
            }
    return commits, fetches


def check_scorer(knobs: Knobs) -> dict[str, Any]:
    """Refuses to measure a scorer that isn't running the setting: the container's environment
    must hold all four values, and the Kafka clients' logged configs the commit and fetch ones."""
    grace, commit, fetch, tick = knobs
    settings = bench.scorer_settings(BOOTSTRAP)
    want = {"reorder_grace_ms": grace, "commit_interval_ms": commit, "fetch_max_wait_ms": fetch}
    want["reorder_tick_ms"] = tick
    got = {key: settings[key] for key in want}
    if got != want:
        raise RuntimeError(f"the scorer's environment has {got}, not {want}")
    logs = subprocess.run(["docker", "logs", SCORER], capture_output=True, text=True, check=True)
    commits, fetches = kafka_client_settings(logs.stdout + logs.stderr)
    if commits != {commit} or fetches != {fetch}:
        raise RuntimeError(
            f"the scorer's Kafka clients use commit.interval.ms {commits} and the main"
            f" consumers' fetch.max.wait.ms {fetches}, not {commit} and {fetch}"
        )
    return settings


def mismatch() -> dict[str, Any]:
    out = subprocess.run(
        [sys.executable, "scripts/measure-m4.py", "partitions", "--fixture", str(SLICE)]
        + ["--rate", str(SLICE_RATE)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def measure(
    name: str, knobs: Knobs, out: Path, profile: bench.Profile, smoke: bool
) -> dict[str, Any]:
    grace, commit, fetch, tick = knobs
    print(
        f"setting {name}: grace {grace} ms, commit {commit} ms, fetch wait {fetch} ms,"
        f" tick {tick} ms",
        flush=True,
    )
    make("kafka-reset", "up", override=override_file(out / f"{name}.yml", knobs))
    settings = check_scorer(knobs)
    parity = mismatch()
    print(f"  mismatch {parity['mismatch_rate']} on {parity['decisions']:,} decisions", flush=True)
    result = bench.run_bench(
        REPO / WORLD,
        [profile],
        from_day=FROM_DAY,
        out=out / name,
        allow_battery=smoke,
        bootstrap=BOOTSTRAP,
    )[0]
    run = result["runs"][0]
    keep = ("produced", "achieved_rate", "driver_limited", "lost", "duplicate_decisions")
    keep += ("dlq_total", "in_service_p99_ms", "by_label", "from_day", "to_day", "power_source")
    keep += ("power_source_after", "thermal_before", "thermal_after", "consumer_lag_max")
    return {
        "setting": name,
        "reorder_grace_ms": grace,
        "commit_interval_ms": commit,
        "fetch_max_wait_ms": fetch,
        "reorder_tick_ms": tick,
        "scorer_settings": settings,
        "mismatch_rate": parity["mismatch_rate"],
        "mismatched_payments": parity["mismatched_payments"],
        "slice_payments": parity["payments"],
        "slice_decisions": parity["decisions"],
        "mismatch_by_feature": parity["by_feature"],
        "slice_send_s": parity["send_s"],
        "slice_achieved_rate": parity["achieved_rate"],
        # A slice sent slower than its rate measures the mismatch at a kinder load.
        "slice_driver_limited": parity["achieved_rate"] < 0.98 * SLICE_RATE,
        "under_limit": parity["mismatch_rate"] is not None
        and parity["mismatch_rate"] < LIMIT
        and parity["decisions"] == parity["payments"],
        "latency_ms": run["latency_ms"],
    } | {key: run[key] for key in keep}


def eligible(row: dict[str, Any]) -> bool:
    """Under the mismatch limit, with no lost, duplicate or DLQ record, and both the load run and
    the slice sent at 98% of their rate or more."""
    errors = row["lost"] or row["duplicate_decisions"] or row["dlq_total"]
    limited = row["driver_limited"] or row["slice_driver_limited"]
    return bool(row["under_limit"]) and not errors and not limited


def best(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The lowest p99 among the eligible settings; a tie goes to lower mismatch."""
    ok = [row for row in rows if eligible(row)]
    return min(ok, key=lambda r: (r["latency_ms"]["p99"], r["mismatch_rate"]), default=None)


def _row(name: str, p99: int, rate: float, ok: bool = True, **flags: Any) -> dict[str, Any]:
    row = {"setting": name, "latency_ms": {"p99": p99}, "mismatch_rate": rate, "under_limit": ok}
    clean = {"lost": 0, "duplicate_decisions": 0, "dlq_total": 0, "driver_limited": False}
    return row | clean | {"slice_driver_limited": False} | flags


# The choice rule, checked on every start.
assert best([_row("A", 300, 0.0002), _row("B", 200, 0.0005), _row("C", 150, 0.01, False)]) == (
    _row("B", 200, 0.0005)
)
assert best([_row("B", 200, 0.0005), _row("C", 200, 0.0001)]) == _row("C", 200, 0.0001)
assert best([_row("E", 50, 0.29, False)]) is None
# A row with lost, duplicate or DLQ records, or a driver that couldn't hold the load run's or the
# slice's rate, is never chosen, however low its p99.
_flagged = [{"lost": 1}, {"duplicate_decisions": 1}, {"dlq_total": 1}, {"driver_limited": True}]
_flagged.append({"slice_driver_limited": True})
assert best([_row("A", 300, 0.0002)] + [_row("G", 100, 0.0001, **f) for f in _flagged]) == (
    _row("A", 300, 0.0002)
)
assert kafka_client_settings(
    '{"message":"StreamsConfig values: \\n\\tcommit.interval.ms = 10\\n"}\n'
    '{"message":"ConsumerConfig values: \\n\\tauto.commit.interval.ms = 5000\\n'
    '\\tclient.id = x-StreamThread-1-consumer\\n\\tfetch.max.wait.ms = 50\\n"}\n'
    '{"message":"ConsumerConfig values: \\n\\tclient.id = x-StateUpdater-1-restore-consumer\\n'
    '\\tfetch.max.wait.ms = 500\\n"}\n'
) == ({10}, {50})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--smoke", action="store_true", help="one 20 s trial, never logged")
    parser.add_argument(
        "--settings", help=f"a comma-separated subset of {','.join(SETTINGS)},F (default: all)"
    )
    args = parser.parse_args()
    smoke = args.smoke
    names = args.settings.split(",") if args.settings else [*SETTINGS, "F"]
    unknown = [name for name in names if name not in SETTINGS and name != "F"]
    if unknown or len(set(names)) < len(names):
        sys.exit(f"--settings takes each of {', '.join(SETTINGS)} and F at most once: {names}")
    if not smoke and power_source() == "Battery Power":
        sys.exit("The logged sweep won't start on battery power (plan D10). Plug the laptop in.")
    if not (REPO / SLICE / "events.jsonl").exists():
        sys.exit(f"{SLICE} is missing: run make parity first.")
    commit, dirty = bench.git_state()
    today = date.today()
    out = REPO / "bench" / "tmp" / f"latency-sweep{'-smoke' if smoke else ''}-{int(time.time())}"
    results_dir = out if smoke else REPO / "bench" / "results"
    path = results_dir / f"{today}-{commit[:7]}-latency-sweep.json"
    if path.exists():
        sys.exit(f"{path} already exists. Move it away first: results are never overwritten.")
    out.mkdir(parents=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    if not (REPO / WORLD / "manifest.json").exists():
        subprocess.run(
            ["uv", "run", "rg-sim", "generate", "--config", "sim/configs/dev.yaml"]
            + ["--seed", str(SEED), "--out", str(WORLD)],
            cwd=REPO,
            check=True,
        )
    profile = bench.PROFILES["sweep"]
    if smoke:
        profile = replace(profile, duration_s=20)
    results: dict[str, Any] = {
        "synthetic_data": bench.SYNTHETIC_DATA,
        "what": "M7 latency sweep (plan Task 8, D9): reorder grace and tick, commit interval and"
        " fetch.max.wait.ms against the 6-partition feature mismatch and end-to-end latency",
        "commit": commit,
        "dirty": dirty,
        "date": today.isoformat(),
        "allow_battery": smoke,
        "profile": asdict(profile),
        "world": {"path": str(WORLD), "seed": SEED, "from_day": FROM_DAY},
        "slice": {"path": str(SLICE), "rate": SLICE_RATE, "mismatch_limit": LIMIT},
        "settings": names if args.settings or not smoke else list(SMOKE),
    }
    rows: list[dict[str, Any]] = []

    def save(row: dict[str, Any]) -> None:
        rows.append(row)
        if "hardware" not in results:  # once the scorer runs, for its Java version
            results["hardware"] = hwinfo()
        chosen = best(rows)
        results.update(rows=rows, chosen=chosen["setting"] if chosen else None)
        partial = path.with_suffix(".tmp")  # renamed over path: an interrupt never truncates it
        partial.write_text(json.dumps(results, indent=2) + "\n")
        partial.replace(path)
        print(f"wrote {path.relative_to(REPO)}", flush=True)

    try:
        todo = {name: SETTINGS[name] for name in names if name != "F"}
        if smoke and not args.settings:
            todo = SMOKE
        for name, knobs in todo.items():
            save(measure(name, knobs, out, profile, smoke))
        if not smoke and "F" in names:
            # F: the best of B to D at a 50 ms fetch wait; A's grace and commit if none of them
            # ran or is eligible.
            pick = best([row for row in rows if row["setting"] in ("B", "C", "D")])
            results["f_from"] = pick["setting"] if pick else "A"
            knobs = SETTINGS[results["f_from"]]._replace(fetch=50)
            save(measure("F", knobs, out, profile, smoke))
    finally:
        print("Putting the stack back on its default settings.", flush=True)
        make("kafka-reset", "up")


if __name__ == "__main__":
    main()
