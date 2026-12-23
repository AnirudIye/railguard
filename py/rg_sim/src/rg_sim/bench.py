"""rg-load run: the load profiles, one repetition at a time, and their results files (plan D4-D6,
D10). Synthetic data: every number is measured on one laptop and names its hardware, profile and
commit (spec 2.6, 15.2).
"""

import json
import math
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

import yaml
from confluent_kafka.admin import AdminClient

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.collect import LiveCollector
from rg_sim.hwinfo import hwinfo, power_source, scorer_env, thermal
from rg_sim.replay import INBOUND_TOPIC, day_counts, load_run, replay

SYNTHETIC_DATA = "Synthetic data. Measured on one laptop; not a production claim."
REPO = CONTRACTS_DIR.parent
SCORER_YML = REPO / "java" / "scorer" / "src" / "main" / "resources" / "application.yml"
RESULTS_START, RESULTS_END = "<!-- results:start -->", "<!-- results:end -->"
# Well above D6's 250 ms step threshold, and two 5 s Prometheus scrapes after the last decision, so
# the snapshot taken at the window's end holds the scorer's last observations.
IDLE_S = 10.0
# Spring's relaxed binding: SCORER_STREAMS_COMMITINTERVALMS in the scorer's environment (compose
# sets it) overrides scorer.streams.commit-interval-ms in application.yml.
SETTINGS = {
    "stream_threads": ("streams", "threads"),
    "commit_interval_ms": ("streams", "commit-interval-ms"),
    "reorder_grace_ms": ("reorder", "grace-ms"),
    "reorder_tick_ms": ("reorder", "tick-ms"),
    "fetch_max_wait_ms": ("streams", "fetch-max-wait-ms"),
}


@dataclass(frozen=True)
class Profile:
    name: str
    rate: float
    duration_s: float
    rate_step: float | None = None
    step_s: float | None = None
    max_rate: float | None = None
    stop_p99_ms: float | None = None
    max_behind_s: float | None = None
    repeat: int = 3

    def step_rates(self) -> list[float]:
        """Each step's rate, as replay's stepped schedule runs it; none for a steady profile."""
        if self.rate_step is None or not self.step_s:
            return []
        steps = round(self.duration_s / self.step_s)
        rates = [self.rate + k * self.rate_step for k in range(steps)]
        return rates if self.max_rate is None else [min(r, self.max_rate) for r in rates]


# Plan D5. The step test runs for the time it takes to reach its 5,000/s cap: 20 steps of 120 s.
PROFILES = {
    profile.name: profile
    for profile in (
        Profile("steady-500", rate=500, duration_s=600),
        Profile("steady-1000", rate=1000, duration_s=600),
        Profile(
            "step",
            rate=250,
            duration_s=20 * 120,
            rate_step=250,
            step_s=120,
            max_rate=5000,
            stop_p99_ms=250,
            max_behind_s=2,
        ),
        Profile("sweep", rate=1000, duration_s=180, repeat=1),
        Profile("demo", rate=1000, duration_s=120, repeat=1),
    )
}


def needed_payments(profile: Profile) -> int:
    """The most payments one run can send."""
    rates = profile.step_rates()
    if rates:
        return round(sum(rates) * (profile.step_s or 0))
    return round(profile.rate * profile.duration_s)


class Refused(Exception):
    """rg-load run won't start; the message says why."""


class WorldTooSmall(Refused):
    pass


class ScorerDown(Refused):
    pass


class DayCursor:
    """Hands each run the next unused sim-days (plan D4): a UETR is never sent twice, which the
    scorer would drop as a duplicate, and event time only moves forward."""

    def __init__(self, day_counts: Mapping[int, int], first_day: int = 1) -> None:
        self._counts = dict(day_counts)
        self._last_day = max(self._counts, default=0)
        self._next = first_day

    def take(self, n: int) -> tuple[int, int]:
        """The smallest run of days from the cursor that holds at least n payments."""
        total = 0
        for day in range(self._next, self._last_day + 1):
            total += self._counts.get(day, 0)
            if total >= n:
                return self._next, day
        raise WorldTooSmall(
            f"The world is too small: days {self._next} to {self._last_day} hold {total:,}"
            f" payments, and the next run needs {n:,}."
        )

    def advance_past(self, day: int) -> None:
        self._next = max(self._next, day + 1)


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _finite(raw: str) -> float | None:
    value = float(raw)
    return value if math.isfinite(value) else None  # NaN: nothing observed in the window


def _ms(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds * 1000, 4)


def _int(value: float | None) -> int | None:
    return None if value is None else round(value)


def prometheus_snapshot(url: str, start_ms: int, end_ms: int) -> dict[str, Any]:
    """The scorer's metrics over exactly the run: each range ends at end_ms and spans back to
    start_ms. An unreachable Prometheus leaves the fields None rather than losing the run."""
    window = f"[{end_ms - start_ms}ms]"
    at = f"{end_ms / 1000:.3f}"

    def query(expr: str) -> list[tuple[dict[str, str], float | None]]:
        address = f"{url}/api/v1/query?{urlencode({'query': expr, 'time': at})}"
        with urlopen(address, timeout=30) as response:
            body = json.load(response)
        return [(row["metric"], _finite(row["value"][1])) for row in body["data"]["result"]]

    def one(expr: str) -> float | None:
        rows = query(expr)
        return rows[0][1] if rows else None

    scorer = '{job="scorer"}'
    stages = f"sum by (le, stage) (increase(railguard_stage_seconds_bucket{scorer}{window}))"
    eviction = f"sum by (le) (increase(railguard_dedupe_eviction_seconds_bucket{scorer}{window}))"
    try:
        stage_p99 = {m["stage"]: _ms(v) for m, v in query(f"histogram_quantile(0.99, {stages})")}
        dedupe = {
            "eviction_p99_ms": _ms(one(f"histogram_quantile(0.99, {eviction})")),
            # The upper bound of the slowest scan's bucket. The timer's own _max gauge covers the
            # last 2 minutes, which can reach back into the run before this one.
            "eviction_max_ms": _ms(one(f"histogram_quantile(1, {eviction})")),
            "scans": _int(
                one(f"sum(increase(railguard_dedupe_eviction_seconds_count{scorer}{window}))")
            ),
            "entries": _int(one(f"max(railguard_dedupe_entries{scorer})")),
        }
        lag = one(
            f"max(max_over_time(kafka_consumer_fetch_manager_records_lag_max{scorer}{window}))"
        )
    except (OSError, ValueError, KeyError) as error:
        print(f"warning: no Prometheus snapshot from {url} ({error})", file=sys.stderr)
        return dict.fromkeys(
            ("in_service_p99_ms", "stage_p99_ms", "dedupe", "consumer_lag_max"), None
        )
    return {
        "in_service_p99_ms": stage_p99.get("decide"),  # spec 9.7's in-service step (plan D7)
        "stage_p99_ms": stage_p99,
        "dedupe": dedupe,
        "consumer_lag_max": _int(lag),
    }


SCORER_URL = "http://127.0.0.1:8080"


PROBE_FOR_S, PROBE_PAUSE_S = 30.0, 5.0


def _until_answered(ask: Callable[[], Any]) -> Any:
    """ask() until it gives something other than None, for about PROBE_FOR_S: a timeout or a
    rebalance in progress mustn't stop a healthy run. A changed start time is still definitive."""
    answer = ask()
    for _ in range(round(PROBE_FOR_S / PROBE_PAUSE_S)):
        if answer is not None:
            break
        time.sleep(PROBE_PAUSE_S)
        answer = ask()
    return answer


def scorer_healthy() -> bool:
    """The scorer's /actuator/health says UP (after retrying for about 30 s)."""

    def ask() -> bool | None:
        try:
            with urlopen(f"{SCORER_URL}/actuator/health", timeout=5) as response:
                return True if json.load(response).get("status") == "UP" else None
        except (OSError, ValueError, HTTPException):  # refused, timed out, 503, cut off, not JSON
            return None

    return bool(_until_answered(ask))


def scorer_start_time() -> float | None:
    """process_start_time_seconds from the scorer's /actuator/prometheus; None if it won't say
    after retrying for about 30 s. It changes when the container is restarted, or killed and
    brought back."""

    def ask() -> float | None:
        try:
            with urlopen(f"{SCORER_URL}/actuator/prometheus", timeout=5) as response:
                for line in response.read().decode().splitlines():
                    if line.startswith("process_start_time_seconds"):
                        return float(line.rsplit(" ", 1)[1])
        except (OSError, ValueError, HTTPException):
            pass
        return None

    return _until_answered(ask)  # type: ignore[no-any-return]


def inbound_partitions(bootstrap: str) -> int:
    topics = AdminClient({"bootstrap.servers": bootstrap}).list_topics(timeout=30).topics
    return len(topics[INBOUND_TOPIC].partitions)


def scorer_settings(bootstrap: str) -> dict[str, Any]:
    """What the running scorer uses: application.yml, as the container's environment overrides
    it, and the inbound topic's partitions from Kafka's metadata."""
    scorer = yaml.safe_load(SCORER_YML.read_text())["scorer"]
    env = scorer_env()
    settings: dict[str, Any] = {"partitions": inbound_partitions(bootstrap)}
    for key, (group, name) in SETTINGS.items():
        variable = f"SCORER_{group}_{name.replace('-', '')}".upper()
        settings[key] = int(env.get(variable, scorer[group][name]))
    return settings


def git_state() -> tuple[str, bool]:
    """The commit checked out, and whether the working tree differs from it."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()

    return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))


def target_rate(profile: Profile, elapsed_s: float) -> float:
    """The mean rate the schedule asked for over the replay's elapsed time."""
    rates = profile.step_rates()
    step_s = profile.step_s or 0.0
    if not rates or elapsed_s <= 0:
        return profile.rate
    asked = sum(r * min(max(elapsed_s - k * step_s, 0.0), step_s) for k, r in enumerate(rates))
    return asked / elapsed_s


def _verdict(
    profile: Profile, sent: Mapping[str, Any], summary: Mapping[str, Any]
) -> tuple[bool, str]:
    """driver_limited, and D6's stop_reason, naming what stopped the run first: p99, driver,
    errors, max_rate or end. Errors that came after a failed step stay in errors and dlq_total.

    A replayer more than 1% of step_s behind leaves that much of a step unsent when the step is
    judged, which fails the step on p99 before replay's own 2 s limit stops it, so that failure is
    the driver's (Review Focus 1). max_behind_s is the worst lag over the whole run, and stays in
    the results to show smaller lags.
    """
    stopped = sent["stopped_by"]
    failed = any(step["verdict"] == "failed" for step in summary["steps"])
    behind = profile.step_s is not None and sent["max_behind_s"] > 0.01 * profile.step_s
    driver = stopped == "driver" or (stopped != "errors" and failed and behind)
    limited = driver or sent["achieved_rate"] < 0.98 * target_rate(profile, sent["elapsed_s"])
    if driver:
        return limited, "driver"
    if stopped == "errors":  # replay stopped on a failed delivery
        return limited, "errors"
    if failed:
        return limited, "p99"
    if stopped == "signal":  # the collector stopped it, and not for a step: a DLQ record
        return limited, "errors"
    if stopped == "duration" and profile.rate_step is not None:
        return limited, "max_rate"
    return limited, "end"


def _power(allow_battery: bool) -> str | None:
    """pmset's power source, refusing battery unless allowed (plan D10); None if unknown."""
    source = power_source()
    if source == "Battery Power" and not allow_battery:
        raise Refused(
            "rg-load run won't start a run on battery power (plan D10). Plug the laptop in, or"
            " pass --allow-battery for runs you won't log."
        )
    return source


def run_profile(
    profile: Profile,
    world: Path,
    cursor: DayCursor,
    *,
    bootstrap: str,
    prometheus: str = "http://127.0.0.1:9090",
    push_url: str | None = "127.0.0.1:9091",
    allow_battery: bool = False,
    n: int = 1,
) -> dict[str, Any]:
    """Repetition n of profile, on the cursor's next days (plan D4-D6, D10)."""
    power, thermal_before = _power(allow_battery), thermal()
    started_at = scorer_start_time()
    if not scorer_healthy() or started_at is None:
        raise ScorerDown(
            f"The scorer isn't healthy: {SCORER_URL}/actuator/health doesn't say UP, or"
            f" /actuator/prometheus doesn't answer. Stopping before {profile.name} run {n}."
        )
    from_day, to_day = cursor.take(needed_payments(profile))
    run = load_run(world, from_day, to_day)
    run_id = f"{run.run_id}-{profile.name}-{n}"
    with LiveCollector(
        bootstrap,
        run_id,
        step_s=profile.step_s,
        step_rates=profile.step_rates(),
        stop_p99_ms=profile.stop_p99_ms,
        push_url=push_url,
    ) as collector:
        sent = replay(
            run,
            bootstrap,
            speed=None,
            rate=profile.rate,
            duration_s=profile.duration_s,
            run_id=run_id,
            rate_step=profile.rate_step,
            step_s=profile.step_s,
            max_rate=profile.max_rate,
            max_behind_s=profile.max_behind_s,
            stop=collector.should_stop,
            on_start=collector.mark_start,
            labels=False,
            stop_on_error=profile.stop_p99_ms is not None,  # the step test stops on any error
        )
        # Only a replay stopped early leaves a step partial; after a full one every step is judged.
        stopped_early = sent["stopped_by"] in ("signal", "driver", "errors")
        cut_at_ms = _now_ms() if stopped_early else None
        # Decisions trail a replay the scorer can't keep up with; a backlog drains in at most
        # about as long as it took to build.
        summary = collector.finish(
            sent["produced"], IDLE_S, 120 + sent["elapsed_s"], cut_at_ms=cut_at_ms
        )
    end_ms = _now_ms()
    # A scorer that restarted (a new start time) or won't answer lost its state or its decisions.
    # A live JVM whose stream client stopped (health DOWN) has lost its decisions too.
    scorer_died = scorer_start_time() != started_at or not scorer_healthy()
    if sent["last_day"] is not None:
        cursor.advance_past(sent["last_day"])
    driver_limited, stop_reason = _verdict(profile, sent, summary)
    return (
        summary
        | sent
        | {"from_day": from_day, "to_day": to_day}
        | {"power_source": power, "power_source_after": power_source()}
        | {"thermal_before": thermal_before, "thermal_after": thermal()}
        | prometheus_snapshot(prometheus, sent["started_wall_ms"], end_ms)
        | {"driver_limited": driver_limited, "stop_reason": stop_reason}
        | {"scorer_died": scorer_died}
    )


def median_run(profile: Profile, runs: Sequence[Mapping[str, Any]]) -> int:
    """D5: the run with the middle p99, or for the step test the middle knee. Runs where the scorer
    died don't count, unless every run died."""

    def key(i: int) -> float:
        if profile.rate_step is not None:
            knee = runs[i]["knee_rate"]
            return -math.inf if knee is None else float(knee)
        p99 = runs[i]["latency_ms"]["p99"]
        return math.inf if p99 is None else float(p99)  # nothing received: the slowest

    alive = [i for i, run in enumerate(runs) if not run.get("scorer_died")] or list(
        range(len(runs))
    )
    return sorted(alive, key=key)[(len(alive) - 1) // 2]


def _min_max(values: Iterable[float | None]) -> list[float] | None:
    present = [v for v in values if v is not None]
    return [min(present), max(present)] if present else None


def spread(profile: Profile, runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """D5: the lowest and highest value across the runs where the scorer lived."""
    runs = [run for run in runs if not run.get("scorer_died")] or runs
    result = {
        "p50_ms": _min_max(run["latency_ms"]["p50"] for run in runs),
        "p99_ms": _min_max(run["latency_ms"]["p99"] for run in runs),
        "achieved_rate": _min_max(run["achieved_rate"] for run in runs),
    }
    if profile.rate_step is not None:
        result["knee_rate"] = _min_max(run["knee_rate"] for run in runs)
    return result


def results_path(out: Path, profile: str, commit: str, day: date) -> Path:
    return out / f"{day.isoformat()}-{commit[:7]}-{profile}.json"


def _shown(path: Path) -> str:
    """The path from the repo root, or only its name: an absolute path names the user."""
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return path.name


def run_bench(
    world: Path,
    profiles: Sequence[Profile],
    *,
    from_day: int,
    out: Path,
    allow_battery: bool,
    bootstrap: str,
) -> list[dict[str, Any]]:
    """Each profile's runs in turn on one day cursor, and a results file per profile.

    Refuses before running anything on battery power (D10), when the world can't give every run
    its days (counting each run as using all the days it may need), or when a results file it
    would write already exists. Each run checks the power source again before it starts. The
    results file is rewritten after each run, so a later failure keeps the runs already done.
    """
    _power(allow_battery)
    counts = day_counts(world)
    trial = DayCursor(counts, from_day)
    for profile in profiles:
        for _ in range(profile.repeat):
            trial.advance_past(trial.take(needed_payments(profile))[1])
    cursor = DayCursor(counts, from_day)
    commit, dirty = git_state()
    day = date.today()
    paths = [results_path(out, profile.name, commit, day) for profile in profiles]
    for profile, path in zip(profiles, paths, strict=True):
        if paths.count(path) > 1:
            raise Refused(f"--profile {profile.name} is given twice; its runs would share a file.")
        if path.exists():
            raise Refused(
                f"{path} already exists. Move it away first: results are never overwritten."
            )
    machine = {
        "hardware": hwinfo(),
        "world": {
            "run_id": json.loads((world / "manifest.json").read_text())["run_id"],
            "path": _shown(world),
        },
        "settings": scorer_settings(bootstrap),
        "allow_battery": allow_battery,
    }
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for profile, path in zip(profiles, paths, strict=True):
        runs: list[dict[str, Any]] = []
        for n in range(1, profile.repeat + 1):
            print(f"{profile.name}: run {n} of {profile.repeat}", file=sys.stderr, flush=True)
            run = run_profile(
                profile, world, cursor, bootstrap=bootstrap, allow_battery=allow_battery, n=n
            )
            print(
                f"  {run['run_id']}: produced {run['produced']:,}, lost {run['lost']:,},"
                f" p99 {run['latency_ms']['p99']} ms, stop {run['stop_reason']}",
                file=sys.stderr,
                flush=True,
            )
            runs.append(run)
            results = (
                {
                    "synthetic_data": SYNTHETIC_DATA,
                    "profile": asdict(profile),
                    "commit": commit,
                    "dirty": dirty,
                    "date": day.isoformat(),
                }
                | machine
                | {"runs": runs, "median_run": median_run(profile, runs)}
                | {"spread": spread(profile, runs)}
            )
            partial = path.with_suffix(".tmp")  # renamed over path: an interrupt never truncates it
            partial.write_text(json.dumps(results, indent=2) + "\n")
            partial.replace(path)
            print(f"wrote {path}", file=sys.stderr, flush=True)
            if run.get("scorer_died"):
                raise ScorerDown(
                    f"The scorer died or restarted during {profile.name} run {n}. The run is in"
                    f" {path} with scorer_died: true, and the sequence stops here."
                )
        written.append(results)
    return written


def _cell(value: float | None, form: str = "{:,}") -> str:
    return "n/a" if value is None else form.format(value)


def _hardware(hardware: Mapping[str, Any]) -> str:
    docker = hardware.get("docker")
    parts = [hardware.get("cpu_model") or "unknown CPU"]
    if docker:
        parts.append(f"Docker {docker['ncpu']} CPUs, {docker['mem_bytes'] / 2**30:.1f} GiB")
    return "; ".join(parts)


COLUMNS = (
    "Profile",
    "Date",
    "Commit",
    "Hardware",
    "Runs",
    "Produced",
    "Lost",
    "Duplicates",
    "DLQ",
    "Timed out",
    "p50 ms",
    "p95 ms",
    "p99 ms",
    "p99.9 ms",
    "Max ms",
    "In-service p99 ms",
    "Achieved/s",
    "Knee/s",
    "Stop",
    "Max behind s",
    "Driver-limited",
    "Scorer died",
)


def render_table(results: Sequence[Mapping[str, Any]]) -> str:
    """One row per results file, from its median run; lost, duplicates and DLQ add up every run."""
    lines = [
        f"{SYNTHETIC_DATA} Each row is a profile's median run (plan D5); lost, duplicates and DLQ"
        " add up all of its runs, and the median skips runs where the scorer died."
        " Timed out counts runs whose collector stopped waiting, so their"
        " lost may include late decisions.",
        "",
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    for result in results:
        runs = result["runs"]
        median = runs[result["median_run"]]
        latency = median["latency_ms"]
        if median.get("scorer_died"):  # every run died: a dead run's latency isn't a result
            latency = dict.fromkeys(latency)
            median = median | {"in_service_p99_ms": None}
        row = [
            result["profile"]["name"],
            result["date"],
            result["commit"][:7] + (" (dirty)" if result["dirty"] else ""),
            _hardware(result["hardware"]),
            str(len(runs)),
            _cell(median["produced"]),
            _cell(sum(run["lost"] for run in runs)),
            _cell(sum(run["duplicate_decisions"] for run in runs)),
            _cell(sum(run["dlq_total"] for run in runs)),
            f"{sum(bool(run['timed_out']) for run in runs)} of {len(runs)}",
            _cell(latency["p50"]),
            _cell(latency["p95"]),
            _cell(latency["p99"]),
            _cell(latency["p999"]),
            _cell(latency["max"]),
            _cell(median["in_service_p99_ms"], "{:.3f}"),
            _cell(median["achieved_rate"], "{:,.0f}"),
            _cell(median["knee_rate"], "{:,.0f}"),
            median["stop_reason"],
            _cell(median["max_behind_s"], "{:.3f}"),
            f"{sum(bool(run['driver_limited']) for run in runs)} of {len(runs)}",
            f"{sum(bool(run.get('scorer_died')) for run in runs)} of {len(runs)}",
        ]
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def update_readme(readme: Path, table: str) -> None:
    """Replace what sits between the README's results markers with table."""
    text = readme.read_text()
    start, end = text.find(RESULTS_START), text.find(RESULTS_END)
    if start < 0 or end < start:
        raise ValueError(f"{readme} needs {RESULTS_START} and, after it, {RESULTS_END}")
    readme.write_text(text[: start + len(RESULTS_START)] + "\n" + table + "\n" + text[end:])
