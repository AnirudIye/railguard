"""rg-load run: the profiles, the day cursor, the runner's verdicts and the results files (plan
D4-D6, D10). Replay, the collector, Prometheus and pmset are fakes here; the demo run is live."""

import getpass
import io
import json
import socket
import time
from dataclasses import asdict
from datetime import date
from http.client import IncompleteRead
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from typer.testing import CliRunner

from rg_common.contracts import CONTRACTS_DIR
from rg_sim import bench
from rg_sim.bench import (
    PROFILES,
    SYNTHETIC_DATA,
    DayCursor,
    Profile,
    Refused,
    ScorerDown,
    WorldTooSmall,
    median_run,
    needed_payments,
    prometheus_snapshot,
    results_path,
    run_bench,
    run_profile,
    scorer_settings,
    spread,
    update_readme,
)
from rg_sim.cli import load_app
from rg_sim.collect import LatencyBook

runner = CliRunner()


def test_cursor_hands_out_consecutive_days() -> None:
    cursor = DayCursor({1: 100, 2: 100, 3: 100, 4: 100})
    assert cursor.take(150) == (1, 2)
    cursor.advance_past(2)
    assert cursor.take(50) == (3, 3)


def test_day_cursor_never_reuses_a_day() -> None:
    cursor = DayCursor({1: 100, 2: 100, 3: 100, 4: 100})
    cursor.advance_past(2)
    cursor.advance_past(1)  # an earlier day never moves it back
    assert all(cursor.take(n)[0] >= 3 for n in (1, 100, 200))


def test_refuses_a_world_too_small_for_the_profiles() -> None:
    with pytest.raises(WorldTooSmall):
        DayCursor({1: 100}).take(101)


def test_needed_payments_for_the_step_profile() -> None:
    assert needed_payments(PROFILES["step"]) == 250 * 120 * sum(range(1, 21))  # 6,300,000


def _run(p50: int, p99: int, rate: float, knee: float | None = None) -> dict[str, Any]:
    return {
        "latency_ms": {"p50": p50, "p95": p99 - 1, "p99": p99},
        "achieved_rate": rate,
        "knee_rate": knee,
    }


def test_steady_median_is_the_middle_p99_and_spread_is_min_max() -> None:
    runs = [_run(40, 120, 999.0), _run(35, 90, 1000.0), _run(60, 300, 990.0)]
    assert median_run(PROFILES["steady-1000"], runs) == 0
    assert spread(PROFILES["steady-1000"], runs) == {
        "p50_ms": [35, 60],
        "p99_ms": [90, 300],
        "achieved_rate": [990.0, 1000.0],
    }


def test_step_median_is_the_middle_knee() -> None:
    # By p99 the middle run would be the third; by knee it is the first.
    runs = [_run(40, 300, 900.0, 2000), _run(35, 100, 800.0, 1500), _run(60, 200, 950.0, 2500)]
    assert median_run(PROFILES["step"], runs) == 0
    assert spread(PROFILES["step"], runs)["knee_rate"] == [1500, 2500]


# A step test in miniature: 1 s steps of 10, 20, ... 200 payments.
TINY_STEP = Profile(
    "step",
    rate=10,
    duration_s=20,
    rate_step=10,
    step_s=1,
    max_rate=200,
    stop_p99_ms=250,
    max_behind_s=2,
    repeat=1,
)


class FakeCollector:
    """LiveCollector without Kafka: a real LatencyBook, judged at finish the way the child does."""

    made: list["FakeCollector"] = []
    dlq_total = 0  # DLQ records finish reports

    def __init__(
        self,
        bootstrap: str,
        run_id: str,
        *,
        step_s: float | None = None,
        step_rates: list[float] | tuple[float, ...] = (),
        stop_p99_ms: float | None = None,
        push_url: str | None = None,
    ) -> None:
        self.run_id = run_id
        self.book = LatencyBook(step_s, step_rates)
        self.stop_p99_ms = stop_p99_ms
        self.finished: dict[str, Any] = {}
        FakeCollector.made.append(self)

    def __enter__(self) -> "FakeCollector":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    def mark_start(self, wall_ms: int) -> None:
        self.book.start(wall_ms)

    def should_stop(self) -> bool:
        return False

    def finish(
        self, expect: int, idle_s: float, timeout_s: float, *, cut_at_ms: int | None = None
    ) -> dict[str, Any]:
        self.finished = {"expect": expect, "idle_s": idle_s, "timeout_s": timeout_s}
        self.finished["cut_at_ms"] = cut_at_ms
        if cut_at_ms is not None:
            self.book.end(cut_at_ms)
        for k in range(len(self.book.step_rates)):
            self.book.judge(k, 2**62, self.stop_p99_ms or 250)
        summary = self.book.summary()
        return summary | {
            "dlq_total": self.dlq_total,
            "dlq_by_code": {"PARSE_ERROR": self.dlq_total} if self.dlq_total else {},
            "lost": expect - summary["unique_uetrs"] - self.dlq_total,
            "timed_out": False,
        }


class FakeReplay:
    """Sends nothing: it feeds the collector's book the decisions of the first `full_steps` steps
    (latency 20 ms, or 400 ms for `slow_step`) and reports `pacing`, started `elapsed_s` ago."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.full_steps = 0
        self.slow_step: int | None = None
        self.pacing: dict[str, Any] = {}
        self.windows: list[tuple[int, int]] = []  # Prometheus windows asked for
        self.healthy = True  # the scorer's /actuator/health says UP
        self.start_time: float | None = 1000.0  # its process_start_time_seconds; None: no answer
        self.during_replay: Any = None  # called with the replay's number, to change the scorer

    def __call__(self, run: Any, bootstrap: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.during_replay:
            self.during_replay(len(self.calls))
        start = time.time_ns() // 1_000_000 - int(self.pacing["elapsed_s"] * 1000)
        kwargs["on_start"](start)
        book = FakeCollector.made[-1].book
        for k in range(self.full_steps):
            latency = 400 if k == self.slow_step else 20
            for i in range(int(book.step_rates[k])):
                sent = start + k * 1000 + i
                book.add(f"u{k}-{i}", sent, sent + latency, "rules_only")
        return {
            "run_id": kwargs["run_id"],
            "produced": book.decisions,
            "errors": 0,
            "started_wall_ms": start,
            "last_day": 3,
        } | self.pacing


@pytest.fixture
def fake_replay(monkeypatch: pytest.MonkeyPatch) -> FakeReplay:
    fake = FakeReplay()
    FakeCollector.made = []
    FakeCollector.dlq_total = 0

    def snapshot(url: str, start_ms: int, end_ms: int) -> dict[str, Any]:
        fake.windows.append((start_ms, end_ms))
        return {"in_service_p99_ms": 0.012}

    monkeypatch.setattr(bench, "replay", fake)
    monkeypatch.setattr(bench, "load_run", lambda world, f, t: SimpleNamespace(run_id="w1"))
    monkeypatch.setattr(bench, "LiveCollector", FakeCollector)
    monkeypatch.setattr(bench, "prometheus_snapshot", snapshot)
    monkeypatch.setattr(bench, "power_source", lambda: "AC Power")
    monkeypatch.setattr(bench, "thermal", lambda: "Note: no thermal warning")
    monkeypatch.setattr(bench, "scorer_healthy", lambda: fake.healthy)
    monkeypatch.setattr(bench, "scorer_start_time", lambda: fake.start_time)
    return fake


def test_runner_names_the_driver_limit(fake_replay: FakeReplay) -> None:
    # Steps 1 to 8 pass; the replayer falls 2 s behind 0.5 s into step 9 and stops.
    fake_replay.full_steps = 8
    fake_replay.pacing = {"elapsed_s": 8.5, "achieved_rate": 40.0, "max_behind_s": 2.1}
    fake_replay.pacing["stopped_by"] = "driver"
    cursor = DayCursor({d: 1_000 for d in range(1, 6)})
    result = run_profile(TINY_STEP, Path("w"), cursor, bootstrap="b", push_url=None)
    assert (result["stop_reason"], result["driver_limited"]) == ("driver", True)
    assert result["knee_rate"] == 80  # step 8's rate
    assert result["steps"][8]["verdict"] == "partial"
    assert FakeCollector.made[0].finished["cut_at_ms"] is not None
    call = fake_replay.calls[0]
    assert call["labels"] is False and call["speed"] is None
    assert call["stop"] == FakeCollector.made[0].should_stop
    assert call["on_start"] == FakeCollector.made[0].mark_start
    assert call["run_id"] == "w1-step-1"
    assert (call["rate"], call["rate_step"], call["step_s"], call["max_rate"]) == (10, 10, 1, 200)
    assert (call["duration_s"], call["max_behind_s"]) == (20, 2)
    assert (result["from_day"], result["to_day"]) == (1, 3)  # 2,100 payments at 1,000 a day
    assert cursor.take(1) == (4, 4)  # advanced past the replay's last day


@pytest.mark.parametrize(
    ("behind_s", "reason", "limited"), [(0.05, "driver", True), (0.005, "p99", False)]
)
def test_a_p99_failure_with_the_replayer_behind_names_the_driver(
    fake_replay: FakeReplay, behind_s: float, reason: str, limited: bool
) -> None:
    # Step 8 fails its p99 and the collector stops the replay inside step 9. A replayer more than
    # 1% of step_s behind left that much of step 8 unsent, so the driver failed it (plan D6).
    fake_replay.full_steps, fake_replay.slow_step = 8, 7
    fake_replay.pacing = {"elapsed_s": 8.5, "achieved_rate": 47.6, "max_behind_s": behind_s}
    fake_replay.pacing["stopped_by"] = "signal"
    cursor = DayCursor({d: 1_000 for d in range(1, 6)})
    result = run_profile(TINY_STEP, Path("w"), cursor, bootstrap="b", push_url=None)
    assert (result["stop_reason"], result["driver_limited"]) == (reason, limited)
    assert result["max_behind_s"] == behind_s
    assert result["knee_rate"] == 70
    assert result["steps"][7]["verdict"] == "failed"


@pytest.mark.parametrize(("achieved", "limited"), [(999.5, False), (970.0, True)])
def test_a_full_steady_run_is_judged_in_full_and_flags_a_slow_driver(
    fake_replay: FakeReplay, achieved: float, limited: bool
) -> None:
    fake_replay.pacing = {"elapsed_s": 2.0, "achieved_rate": achieved, "max_behind_s": 0.01}
    fake_replay.pacing["stopped_by"] = "duration"
    steady = Profile("steady-1000", rate=1000, duration_s=2, repeat=1)
    cursor = DayCursor({1: 5_000})
    result = run_profile(steady, Path("w"), cursor, bootstrap="b", push_url=None, n=2)
    assert (result["stop_reason"], result["driver_limited"]) == ("end", limited)
    assert FakeCollector.made[0].finished["cut_at_ms"] is None
    assert FakeCollector.made[0].run_id == "w1-steady-1000-2"
    assert result["in_service_p99_ms"] == 0.012
    assert result["power_source"] == "AC Power"
    assert result["thermal_before"] and result["thermal_after"]
    ((start, end),) = fake_replay.windows
    assert start == result["started_wall_ms"] and end >= start + 2_000


@pytest.mark.parametrize(
    ("stopped_by", "dlq", "slow_step", "reason", "knee"),
    [
        ("errors", 0, None, "errors", 30),  # a producer error stopped the replay in step 4
        ("signal", 1, None, "errors", 30),  # a DLQ record made the collector stop it in step 4
        ("signal", 1, 2, "p99", 20),  # step 3 failed first; a DLQ record came after
    ],
)
def test_an_error_stops_a_step_run_and_keeps_later_steps_out_of_the_knee(
    fake_replay: FakeReplay,
    stopped_by: str,
    dlq: int,
    slow_step: int | None,
    reason: str,
    knee: int,
) -> None:
    fake_replay.full_steps, fake_replay.slow_step = 3, slow_step
    fake_replay.pacing = {"elapsed_s": 3.5, "achieved_rate": 30.0, "max_behind_s": 0.001}
    fake_replay.pacing["stopped_by"] = stopped_by
    FakeCollector.dlq_total = dlq
    cursor = DayCursor({d: 1_000 for d in range(1, 6)})
    result = run_profile(TINY_STEP, Path("w"), cursor, bootstrap="b", push_url=None)
    assert fake_replay.calls[0]["stop_on_error"] is True
    assert FakeCollector.made[0].finished["cut_at_ms"] is not None
    assert result["steps"][3]["verdict"] == "partial"
    assert (result["stop_reason"], result["knee_rate"]) == (reason, knee)
    assert result["dlq_total"] == dlq  # still shown when a p99 failure came first


def test_a_step_run_that_reaches_the_cap_stops_on_max_rate(fake_replay: FakeReplay) -> None:
    fake_replay.full_steps = 20
    fake_replay.pacing = {"elapsed_s": 20.0, "achieved_rate": 105.0, "max_behind_s": 0.001}
    fake_replay.pacing["stopped_by"] = "duration"
    cursor = DayCursor({d: 1_000 for d in range(1, 6)})
    result = run_profile(TINY_STEP, Path("w"), cursor, bootstrap="b", push_url=None)
    assert FakeCollector.made[0].finished["cut_at_ms"] is None
    assert (result["stop_reason"], result["knee_rate"], result["driver_limited"]) == (
        "max_rate",
        200,
        False,
    )


def test_each_run_checks_and_records_the_power_source(
    fake_replay: FakeReplay, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_replay.pacing = {"elapsed_s": 2.0, "achieved_rate": 1000.0, "max_behind_s": 0.01}
    fake_replay.pacing["stopped_by"] = "duration"
    steady = Profile("steady-1000", rate=1000, duration_s=2, repeat=1)

    def run(allow_battery: bool = False) -> dict[str, Any]:
        cursor = DayCursor({1: 5_000})
        return run_profile(
            steady, Path("w"), cursor, bootstrap="b", push_url=None, allow_battery=allow_battery
        )

    monkeypatch.setattr(bench, "power_source", lambda: "Battery Power")
    with pytest.raises(Refused, match="battery"):
        run()
    assert fake_replay.calls == []
    assert run(allow_battery=True)["power_source"] == "Battery Power"
    readings = iter(["AC Power", "Battery Power"])
    monkeypatch.setattr(bench, "power_source", lambda: next(readings))
    result = run()
    assert (result["power_source"], result["power_source_after"]) == ("AC Power", "Battery Power")
    monkeypatch.setattr(bench, "power_source", lambda: None)  # pmset failed: unknown, so it runs
    assert run()["power_source"] is None


def test_prometheus_window_is_exactly_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[dict[str, list[str]]] = []

    def answer(expr: str) -> list[dict[str, Any]]:
        if "by (le, stage)" in expr:
            return [
                {"metric": {"stage": "decide"}, "value": [0, "0.000012"]},
                {"metric": {"stage": "score"}, "value": [0, "NaN"]},
            ]
        values = {
            "histogram_quantile(0.99, sum by (le) (increase(railguard_dedupe": "0.03",
            "histogram_quantile(1, ": "0.0447",
            "_count": "6.2",
            "railguard_dedupe_entries": "247532",
            "records_lag_max": "15",
        }
        value = next(v for key, v in values.items() if key in expr)
        return [{"metric": {}, "value": [0, value]}]

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        query = parse_qs(urlsplit(url).query)
        asked.append(query)
        body = {"status": "success", "data": {"result": answer(query["query"][0])}}
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(bench, "urlopen", urlopen)
    snapshot = prometheus_snapshot("http://prom", start_ms=1_000_000, end_ms=1_600_500)
    assert all(q["time"] == ["1600.500"] for q in asked)
    assert all("[600500ms]" in q["query"][0] for q in asked if "[" in q["query"][0])
    assert snapshot == {
        "in_service_p99_ms": 0.012,
        "stage_p99_ms": {"decide": 0.012, "score": None},
        "dedupe": {"eviction_p99_ms": 30.0, "eviction_max_ms": 44.7, "scans": 6, "entries": 247532},
        "consumer_lag_max": 15,
    }


def test_an_unreachable_prometheus_leaves_the_snapshot_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(url: str, timeout: float) -> io.BytesIO:
        raise URLError("connection refused")

    monkeypatch.setattr(bench, "urlopen", refuse)
    snapshot = prometheus_snapshot("http://prom", start_ms=0, end_ms=1_000)
    assert snapshot["in_service_p99_ms"] is None and snapshot["consumer_lag_max"] is None


def test_settings_are_the_scorers_effective_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "inbound_partitions", lambda bootstrap: 6)
    env = {"SCORER_STREAMS_COMMITINTERVALMS": "100", "SCORER_REGISTRY_URL": "http://r"}
    monkeypatch.setattr(bench, "scorer_env", lambda: env)
    yml = CONTRACTS_DIR.parent / "java" / "scorer" / "src" / "main" / "resources"
    scorer = yaml.safe_load((yml / "application.yml").read_text())["scorer"]
    assert scorer_settings("b") == {
        "partitions": 6,
        "stream_threads": scorer["streams"]["threads"],
        "commit_interval_ms": 100,  # compose's override, not the file's value
        "reorder_grace_ms": scorer["reorder"]["grace-ms"],
        "reorder_tick_ms": scorer["reorder"]["tick-ms"],
        "fetch_max_wait_ms": scorer["streams"]["fetch-max-wait-ms"],
    }


def test_the_world_path_is_recorded_from_the_repo_root_or_as_a_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    full = Path("data", "runs", "full")
    assert bench._shown(bench.REPO / full) == str(full)
    monkeypatch.chdir("/")  # from here, a path into the repo starts with Users/<name>
    assert bench._shown(Path(*bench.REPO.parts[1:]) / full) == str(full)
    assert bench._shown(tmp_path / "elsewhere" / "world") == "world"


def test_results_file_name() -> None:
    assert (
        results_path(Path("b"), "steady-1000", "abc1234def", date(2026, 12, 9)).name
        == "2026-12-09-abc1234-steady-1000.json"
    )


HARDWARE = {
    "cpu_model": "Test CPU",
    "docker": {"ncpu": 8, "mem_bytes": 8 * 2**30, "server_version": "29"},
}


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    world = tmp_path / "world"
    world.mkdir()
    (world / "manifest.json").write_text(json.dumps({"run_id": "w1"}))
    calls: list[tuple[str, int, int, int]] = []

    def run(
        profile: Profile,
        world: Path,
        cursor: DayCursor,
        *,
        bootstrap: str,
        prometheus: str = "",
        push_url: str | None = None,
        allow_battery: bool = False,
        n: int = 1,
    ) -> dict[str, Any]:
        if state.fail_at == (profile.name, n):
            raise RuntimeError("the collector failed")
        from_day, to_day = cursor.take(needed_payments(profile))
        cursor.advance_past(to_day)
        calls.append((profile.name, n, from_day, to_day))
        latency = {"p50": 30 + n, "p90": 50, "p95": 70, "p99": 80 + n, "p999": 95, "max": 120}
        return {
            "run_id": f"w1-{profile.name}-{n}",
            "produced": 120_000,
            "lost": 0,
            "duplicate_decisions": 0,
            "dlq_total": 0,
            "timed_out": False,
            "latency_ms": latency,
            "in_service_p99_ms": 0.012,
            "achieved_rate": 999.9,
            "knee_rate": None,
            "stop_reason": "end",
            "max_behind_s": 0.004,
            "driver_limited": False,
        }

    monkeypatch.setattr(bench, "run_profile", run)
    monkeypatch.setattr(bench, "day_counts", lambda world: {d: 100_000 for d in range(1, 31)})
    monkeypatch.setattr(bench, "power_source", lambda: "AC Power")
    monkeypatch.setattr(bench, "hwinfo", lambda: HARDWARE)
    monkeypatch.setattr(bench, "git_state", lambda: ("abc1234def5678", True))
    settings = {"partitions": 6, "stream_threads": 3, "commit_interval_ms": 10}
    monkeypatch.setattr(bench, "scorer_settings", lambda bootstrap: settings)
    state = SimpleNamespace(world=world, out=tmp_path / "out", calls=calls, settings=settings)
    state.fail_at = None  # (profile, n) of a run that raises
    return state


def _invoke(fake_run: SimpleNamespace, *args: str) -> Any:
    return runner.invoke(
        load_app, ["run", "--world", str(fake_run.world), "--out", str(fake_run.out), *args]
    )


def test_results_name_hardware_profile_and_commit(fake_run: SimpleNamespace) -> None:
    result = _invoke(fake_run, "--profile", "demo")
    assert result.exit_code == 0, result.output
    path = fake_run.out / f"{date.today().isoformat()}-abc1234-demo.json"
    text = path.read_text()
    saved = json.loads(text)
    assert saved["synthetic_data"] == SYNTHETIC_DATA
    assert SYNTHETIC_DATA == "Synthetic data. Measured on one laptop; not a production claim."
    assert saved["profile"] == asdict(PROFILES["demo"])
    assert (saved["commit"], saved["dirty"], saved["date"]) == (
        "abc1234def5678",
        True,
        date.today().isoformat(),
    )
    assert saved["hardware"] == HARDWARE
    assert saved["world"] == {"run_id": "w1", "path": "world"}  # never an absolute path
    assert saved["settings"] == fake_run.settings
    assert saved["allow_battery"] is False
    assert [run["run_id"] for run in saved["runs"]] == ["w1-demo-1"]
    assert saved["median_run"] == 0
    assert saved["spread"]["p99_ms"] == [81, 81]
    assert socket.gethostname() not in text and getpass.getuser() not in text
    assert "120,000" in result.stdout and "Synthetic data" in result.stdout


def test_one_cursor_runs_through_every_profile(fake_run: SimpleNamespace) -> None:
    result = _invoke(fake_run, "--profile", "demo", "--profile", "sweep", "--repeat", "2")
    assert result.exit_code == 0, result.output
    # 120,000 and 180,000 payments at 100,000 a day; each run starts after the last one's days.
    assert fake_run.calls == [
        ("demo", 1, 1, 2),
        ("demo", 2, 3, 4),
        ("sweep", 1, 5, 6),
        ("sweep", 2, 7, 8),
    ]
    sweep = json.loads(next(fake_run.out.glob("*-sweep.json")).read_text())
    assert sweep["profile"]["repeat"] == 2


def test_run_refuses_a_world_too_small_before_running(
    fake_run: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bench, "day_counts", lambda world: {d: 100_000 for d in range(1, 4)})
    result = _invoke(fake_run, "--profile", "demo", "--profile", "sweep")  # needs 4 days
    assert result.exit_code == 1
    assert "too small" in result.stderr
    assert fake_run.calls == []


def test_refuses_on_battery_unless_allowed(
    fake_run: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bench, "power_source", lambda: "Battery Power")
    refused = _invoke(fake_run, "--profile", "demo")
    assert refused.exit_code == 1
    assert "battery" in refused.stderr
    assert fake_run.calls == [] and not fake_run.out.exists()
    allowed = _invoke(fake_run, "--profile", "demo", "--allow-battery")
    assert allowed.exit_code == 0, allowed.output
    (path,) = fake_run.out.glob("*.json")
    assert json.loads(path.read_text())["allow_battery"] is True


def test_completed_runs_are_kept_when_a_later_run_fails(fake_run: SimpleNamespace) -> None:
    fake_run.fail_at = ("demo", 2)
    result = _invoke(fake_run, "--profile", "demo", "--repeat", "3")
    assert isinstance(result.exception, RuntimeError)
    (path,) = fake_run.out.glob("*.json")
    saved = json.loads(path.read_text())
    assert [run["run_id"] for run in saved["runs"]] == ["w1-demo-1"]
    assert saved["median_run"] == 0 and saved["spread"]["p99_ms"] == [81, 81]


def test_an_existing_results_file_is_never_overwritten(fake_run: SimpleNamespace) -> None:
    fake_run.out.mkdir()
    logged = fake_run.out / f"{date.today().isoformat()}-abc1234-demo.json"
    logged.write_text("a logged result\n")
    result = _invoke(fake_run, "--profile", "sweep", "--profile", "demo")
    assert result.exit_code == 1 and "already exists" in result.stderr
    assert logged.read_text() == "a logged result\n"
    twice = _invoke(fake_run, "--profile", "sweep", "--profile", "sweep")
    assert twice.exit_code == 1 and "twice" in twice.stderr
    assert fake_run.calls == [] and list(fake_run.out.iterdir()) == [logged]


def test_unknown_profile_is_refused(fake_run: SimpleNamespace) -> None:
    result = _invoke(fake_run, "--profile", "steady-2000")
    assert result.exit_code == 2
    assert fake_run.calls == []


def test_readme_table_is_replaced_between_markers(
    fake_run: SimpleNamespace, tmp_path: Path
) -> None:
    assert _invoke(fake_run, "--profile", "demo").exit_code == 0
    readme = tmp_path / "README.md"
    readme.write_text("Intro.\n<!-- results:start -->\nold table\n<!-- results:end -->\nOutro.\n")
    result = runner.invoke(
        load_app, ["summary", "--results", str(fake_run.out), "--readme", str(readme)]
    )
    assert result.exit_code == 0, result.output
    text = readme.read_text()
    assert text.startswith("Intro.\n<!-- results:start -->\n")
    assert text.endswith("<!-- results:end -->\nOutro.\n")
    assert "old table" not in text
    assert "| demo |" in text and "abc1234 (dirty)" in text and "Test CPU" in text
    assert "| Stop | Max behind s | Driver-limited |" in text and "| end | 0.004 | 0 of 1 |" in text


def test_summary_tables_profile_results_and_skips_a_latency_sweep_file(
    fake_run: SimpleNamespace, tmp_path: Path
) -> None:
    assert _invoke(fake_run, "--profile", "demo").exit_code == 0
    sweep = {"synthetic_data": SYNTHETIC_DATA, "rows": [{"setting": "A"}], "chosen": "A"}
    (fake_run.out / "2026-12-09-abc1234-latency-sweep.json").write_text(json.dumps(sweep))
    readme = tmp_path / "README.md"
    readme.write_text("<!-- results:start -->\n<!-- results:end -->\n")
    result = runner.invoke(
        load_app, ["summary", "--results", str(fake_run.out), "--readme", str(readme)]
    )
    assert result.exit_code == 0, result.output
    rows = [line for line in readme.read_text().splitlines() if line.startswith("| ")]
    assert [row.split(" | ")[0] for row in rows] == ["| Profile", "| demo"]


def _cells(table: str) -> dict[str, str]:
    header, _, row = table.splitlines()[2:5]
    names, values = ([c.strip() for c in line.strip("|").split("|")] for line in (header, row))
    return dict(zip(names, values, strict=True))


def test_the_table_counts_dlq_and_flags_runs_whose_collector_timed_out() -> None:
    late: dict[str, Any] = {
        "produced": 1_000,
        "lost": 3,
        "duplicate_decisions": 0,
        "dlq_total": 1,
        "timed_out": True,
        "latency_ms": {"p50": 30, "p95": 60, "p99": 80, "p999": 95, "max": 120},
        "in_service_p99_ms": 0.012,
        "achieved_rate": 999.9,
        "knee_rate": None,
        "stop_reason": "end",
        "max_behind_s": 0.004,
        "driver_limited": False,
    }
    on_time = late | {"lost": 0, "dlq_total": 0, "timed_out": False}
    result = {
        "profile": {"name": "steady-1000"},
        "date": "2026-12-10",
        "commit": "abc1234def",
        "dirty": False,
        "hardware": HARDWARE,
        "runs": [late, on_time],
        "median_run": 1,
    }
    cells = _cells(bench.render_table([result]))
    assert (cells["Lost"], cells["DLQ"], cells["Timed out"]) == ("3", "1", "1 of 2")
    assert cells["p95 ms"] == "60"


def test_update_readme_needs_both_markers(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("No markers here.\n")
    with pytest.raises(ValueError, match="results:start"):
        update_readme(readme, "| table |")


DEMO = Profile("demo", rate=1000, duration_s=2, repeat=3)


def _steady_pacing(fake_replay: FakeReplay) -> None:
    fake_replay.pacing = {"elapsed_s": 2.0, "achieved_rate": 1000.0, "max_behind_s": 0.01}
    fake_replay.pacing["stopped_by"] = "duration"


def test_an_unhealthy_scorer_stops_the_sequence_before_any_replay(
    fake_replay: FakeReplay,
) -> None:
    fake_replay.healthy = False
    with pytest.raises(ScorerDown, match="scorer"):
        run_profile(DEMO, Path("w"), DayCursor({1: 5_000}), bootstrap="b", push_url=None)
    assert fake_replay.calls == []


def test_a_scorer_that_restarts_during_run_2_marks_it_and_stops_the_sequence(
    fake_replay: FakeReplay, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _steady_pacing(fake_replay)
    world = tmp_path / "world"
    world.mkdir()
    (world / "manifest.json").write_text(json.dumps({"run_id": "w1"}))
    monkeypatch.setattr(bench, "day_counts", lambda w: {d: 5_000 for d in range(1, 10)})
    monkeypatch.setattr(bench, "hwinfo", lambda: HARDWARE)
    monkeypatch.setattr(bench, "git_state", lambda: ("abc1234def5678", False))
    monkeypatch.setattr(bench, "scorer_settings", lambda bootstrap: {})

    def restart_in_run_2(n: int) -> None:
        if n == 2:
            fake_replay.start_time = 2000.0  # the scorer came back with a new process

    fake_replay.during_replay = restart_in_run_2
    out = tmp_path / "out"
    with pytest.raises(ScorerDown, match="run 2"):
        run_bench(world, [DEMO], from_day=1, out=out, allow_battery=False, bootstrap="b")
    assert len(fake_replay.calls) == 2  # run 3 never started
    (path,) = out.glob("*.json")
    saved = json.loads(path.read_text())
    assert [run["scorer_died"] for run in saved["runs"]] == [False, True]
    assert saved["median_run"] == 0  # run 1 only
    assert saved["spread"] == spread(DEMO, saved["runs"][:1])


def test_a_scorer_that_stops_answering_after_a_run_is_marked_dead(
    fake_replay: FakeReplay,
) -> None:
    _steady_pacing(fake_replay)
    fake_replay.during_replay = lambda n: setattr(fake_replay, "start_time", None)
    run = run_profile(DEMO, Path("w"), DayCursor({1: 5_000}), bootstrap="b", push_url=None)
    assert run["scorer_died"] is True


def test_a_stream_client_that_stops_inside_a_live_jvm_is_marked_dead_and_stops_the_sequence(
    fake_replay: FakeReplay, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _steady_pacing(fake_replay)
    world = tmp_path / "world"
    world.mkdir()
    (world / "manifest.json").write_text(json.dumps({"run_id": "w1"}))
    monkeypatch.setattr(bench, "day_counts", lambda w: {d: 5_000 for d in range(1, 10)})
    monkeypatch.setattr(bench, "hwinfo", lambda: HARDWARE)
    monkeypatch.setattr(bench, "git_state", lambda: ("abc1234def5678", False))
    monkeypatch.setattr(bench, "scorer_settings", lambda bootstrap: {})

    def stream_dies_in_run_2(n: int) -> None:
        if n == 2:
            fake_replay.healthy = False  # same start time: the JVM lives, health goes DOWN

    fake_replay.during_replay = stream_dies_in_run_2
    # run 2's pre-check passed (healthy until its replay), so only the post-run check can see it
    with pytest.raises(ScorerDown, match="run 2"):
        run_bench(
            world, [DEMO], from_day=1, out=tmp_path / "out", allow_battery=False, bootstrap="b"
        )
    assert len(fake_replay.calls) == 2
    (path,) = (tmp_path / "out").glob("*.json")
    saved = json.loads(path.read_text())
    assert [run["scorer_died"] for run in saved["runs"]] == [False, True]


def test_the_table_flags_runs_where_the_scorer_died() -> None:
    ok = _run(30, 80, 999.9) | {"scorer_died": False}
    died = _run(30, 900, 10.0) | {"scorer_died": True}
    for run in (ok, died):
        run["latency_ms"] |= {"p999": 95, "max": 120}
        run.update(
            produced=1, lost=0, duplicate_decisions=0, dlq_total=0, timed_out=False,
            in_service_p99_ms=None, knee_rate=None, stop_reason="end", max_behind_s=0.0,
            driver_limited=False,
        )  # fmt: skip
    result = {
        "profile": {"name": "steady-500"},
        "date": "2026-12-10",
        "commit": "abc1234def",
        "dirty": False,
        "hardware": HARDWARE,
        "runs": [ok, died],
        "median_run": 0,
    }
    assert _cells(bench.render_table([result]))["Scorer died"] == "1 of 2"


def test_a_died_run_in_the_middle_does_not_become_the_median() -> None:
    # Unfiltered, the middle p99 of 100, 150 and 300 is the died run's 150.
    runs = [
        _run(30, 100, 1000.0),
        _run(30, 150, 1000.0) | {"scorer_died": True},
        _run(30, 300, 1000.0),
    ]
    assert median_run(PROFILES["demo"], runs) == 0


def test_a_died_run_does_not_widen_the_spread() -> None:
    runs = [_run(30, 100, 1000.0), _run(5, 10, 10.0) | {"scorer_died": True}, _run(40, 300, 990.0)]
    assert spread(PROFILES["demo"], runs) == spread(PROFILES["demo"], [runs[0], runs[2]])


def test_the_table_publishes_no_latency_when_every_run_died() -> None:
    died = _run(30, 900, 10.0) | {"scorer_died": True}
    died["latency_ms"] |= {"p999": 950, "max": 990}
    died.update(
        produced=1, lost=0, duplicate_decisions=0, dlq_total=0, timed_out=False,
        in_service_p99_ms=0.1, knee_rate=None, stop_reason="end", max_behind_s=0.0,
        driver_limited=False,
    )  # fmt: skip
    result = {
        "profile": {"name": "steady-500"}, "date": "2026-12-10", "commit": "abc1234def",
        "dirty": False, "hardware": HARDWARE, "runs": [died], "median_run": 0,
    }  # fmt: skip
    cells = _cells(bench.render_table([result]))
    assert cells["Scorer died"] == "1 of 1"
    assert [
        cells[c] for c in ("p50 ms", "p95 ms", "p99 ms", "p99.9 ms", "Max ms", "In-service p99 ms")
    ] == ["n/a"] * 6


class _Reply:
    def __init__(self, body: str) -> None:
        self.body = body.encode()

    def __enter__(self) -> "_Reply":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body


def _answers(monkeypatch: pytest.MonkeyPatch, replies: list[Any]) -> list[float]:
    """urlopen gives each reply in turn (an exception is raised); returns the sleeps taken."""
    sleeps: list[float] = []
    queue = iter(replies)

    def urlopen(url: str, timeout: float) -> Any:
        reply = next(queue)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    monkeypatch.setattr(bench, "urlopen", urlopen)
    monkeypatch.setattr(time, "sleep", sleeps.append)
    return sleeps


def test_the_probes_retry_before_giving_up(monkeypatch: pytest.MonkeyPatch) -> None:
    up = _Reply('{"status": "UP"}')
    sleeps = _answers(monkeypatch, [TimeoutError(), _Reply('{"status": "DOWN"}'), up])
    assert bench.scorer_healthy() is True and len(sleeps) == 2
    metrics = 'x 1\nprocess_start_time_seconds{application="railguard-scorer"} 1.7968E9\n'
    _answers(monkeypatch, [URLError("refused"), _Reply(metrics)])
    assert bench.scorer_start_time() == 1.7968e9


def test_the_probes_give_up_after_about_thirty_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps = _answers(monkeypatch, [IncompleteRead(b"")] * 100)
    assert bench.scorer_healthy() is False
    assert 25 <= sum(sleeps) <= 35
    sleeps = _answers(monkeypatch, [_Reply("no metric here\n")] * 100)
    assert bench.scorer_start_time() is None and 25 <= sum(sleeps) <= 35
