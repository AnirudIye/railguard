"""The drift demo (spec 11.5, M8 Task 10): one sim day at a time, from champion v1 through a
structuring drift to challenger v2 as champion. Synthetic data only, measured on one laptop.

    make demo                 # the full world (sim/configs/full.yaml); hours, unattended
    make demo-smoke           # 111 days at twice dev.yaml's size; about 35 minutes

Both targets first empty the inventory and Kafka and start the stack (make inventory-reset
kafka-reset up). The script then:

1. generates the world if absent, trains v1 as of the live-start day as the developer, and
   submits, validates, approves and promotes it to champion (first-model exemption) as the
   validator;
2. restarts the monitor with RG_MONITOR_AUTO_CLOSE=0 (it closes days itself, so serve and the CLI
   never race), replays days 1 to live-start - 1 at --speed max 3 days at a time, and after each
   chunk waits until decision_log plus dlq_log hold every payment of those days and label_log
   every label;
3. for each day from the live-start day to the last: replays it, waits the same way, runs
   rg-monitor close-day and rg-train worker --once on the host (R3), and, before the next day
   replays, validates, approves and shadows a SUBMITTED challenger, or compares a shadow with 3
   closed sim-days and promotes it to champion;
4. checks the decisions on the swap day and the day after for gaps (rg-load collect's gap
   block), and writes reports/demo/<demo_id>/timeline.json and prints the timeline.

Exits non-zero, naming why, if a step fails, no HIGH finding opens, or v2 is never champion.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import yaml
from sqlalchemy import create_engine, text

from rg_common.settings import Settings
from rg_sim.collect import collect
from rg_sim.config import load_config
from rg_sim.hwinfo import hwinfo
from rg_sim.replay import day_counts
from rg_train.labels import DAY_MS, run_start_ms
from rg_wb.report.honesty import structuring_recall
from rg_wb.tiers import TIER_RULES

NOTE = "Synthetic data, measured on one laptop."
COMPOSE = ["docker", "compose", "--env-file", ".env", "-f", "deploy/compose/docker-compose.yml"]
MODEL = "fraud_gbm"
LIVE_START_DAY = 85  # G1
SHADOW_DAYS = 3  # Tier 1 (spec 11.3)
WARMUP_CHUNK_DAYS = 3  # warm-up days per replay; keeps hop-1's unread backlog well under 1 GiB
WAIT_S = 600  # the wait for the monitor's logs: 10 minutes without a new row
# The smoke world: dev.yaml's population and fraud, long enough to train on (an as-of day needs
# 14 warm-up + 15 + 30 maturity days, rg_train.dataset.Splits; at as-of 66, 8 train days, v1
# failed CAL-001, so 80 gives 22) and to tell the whole story, with full.yaml's drift strength
# (Task 4) from a day the world reaches. Population, mule rings and drift strength are doubled
# (Open 25): at dev.yaml's size the worker's v2 calibration slope ranged 0.744 to 0.855 across
# seeds against CAL-001's 0.8 floor (as of day 99); at twice the size, four seeds gave 0.817 to
# 0.844 as of day 95 (where the worker released at 1239d35) and 0.997 as of day 99.
SMOKE = {"days": 111, "live_start": 80, "drift_start": 81, "extra_proceeds_per_day": 32, "scale": 2}


class DemoError(Exception):
    pass


# -- the timeline (pure) --------------------------------------------------------------------------


def _since(drift_start: int, day: int | None) -> int | None:
    return None if day is None else day - drift_start


def _recall(run: dict[str, Any] | None) -> dict[str, Any] | None:
    if run is None:
        return None
    m = run["metrics"]
    return {
        "version": run["version"],
        "day": run["sim_day"],
        "value": m["early_recall"],
        "labels": m["early_recall_labels"],
    }


def build_timeline(
    *,
    drift_start: int,
    runs: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    requests: list[dict[str, Any]],
    steps: dict[str, int | None],
    honesty: dict[str, Any] | None,
    gaps: dict[str, Any] | None,
    planted: bool,
    shadow: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The story from inventory rows: monitoring_runs (version, sim_day, mode, metrics, breaches),
    MONITORING findings, retrain_requests, and the sim days the demo took each workbench step on
    (a step on day d runs after day d closes, before day d+1 replays). shadow: compare-shadow's
    summary on the day v2 was promoted to champion."""
    champion = sorted((r for r in runs if r["mode"] == "CHAMPION"), key=lambda r: r["sim_day"])
    high = next(((r, b) for r in champion for b in r["breaches"] if b["severity"] == "HIGH"), None)
    first = high and {"day": high[0]["sim_day"], "metric": high[1]["metric"], "severity": "HIGH"}
    request = min(requests, key=lambda q: q["id"], default=None)
    by_id = {f["id"]: f for f in findings}
    finding = by_id.get(request["reason_finding_id"]) if request else None
    finding = finding or next((f for f in findings if f["severity"] == "HIGH"), None)
    released = request and request["released_sim_day"]
    v2 = request and request["result_version"]
    swap = steps.get("champion")
    v1 = champion[0]["version"] if champion else None
    before = [r for r in champion if r["version"] == v1 and (swap is None or r["sim_day"] <= swap)]
    after = [r for r in champion if v2 is not None and r["version"] == v2]
    t: dict[str, Any] = {
        "drift_start_day": drift_start,
        "first_breach": first or None,
        "finding": finding
        and {
            "id": finding["id"],
            "open_day": finding["first_sim_day"],
            "metric": finding["metric"],
        },
        "release": released and {"day": released, "condition": request["release_reason"]},
        "v2": {
            "version": v2,
            "submitted_day": steps.get("submitted"),
            "shadow_day": steps.get("shadow"),
            "champion_day": swap,
        },
    }
    t["days_from_drift"] = {
        "first_breach": _since(drift_start, first and first["day"]),
        "finding": _since(drift_start, finding and finding["first_sim_day"]),
        "release": _since(drift_start, released),
        "submitted": _since(drift_start, steps.get("submitted")),
        "shadow": _since(drift_start, steps.get("shadow")),
        "champion": _since(drift_start, swap),
    }
    t["early_recall"] = {
        "before_swap": _recall(before[-1] if before else None),
        "after_swap": _recall(after[-1] if after else None),
    }
    t["early_recall"]["lift"] = recall_lift(t["early_recall"])
    t["shadow_comparison"] = shadow
    t["honesty"], t["gaps"], t["planted"] = honesty, gaps, planted
    t["missing"] = [k for k, v in t["days_from_drift"].items() if v is None]
    return t


def recall_lift(er: dict[str, Any]) -> dict[str, Any]:
    """A10: did v2's post-swap early recall (its last champion run) beat v1's pre-swap value (v1's
    last champion run up to the swap)? A missing value (no run, or too few labels) is a no."""
    pre, post = (r and r["value"] for r in (er["before_swap"], er["after_swap"]))
    missing = [
        f"{name} early recall is missing (no value, or too few labels by the last day)"
        for name, v in (("v1's pre-swap", pre), ("v2's post-swap", post))
        if v is None
    ]
    if missing:
        return {"lifted": False, "reason": "; ".join(missing)}
    if post > pre:
        return {"lifted": True, "reason": f"v2 lifted early recall: {post:.3f} > {pre:.3f}"}
    return {
        "lifted": False,
        "reason": f"v2's post-swap early recall {post:.3f} is not above v1's pre-swap {pre:.3f}",
    }


def timeline_table(t: dict[str, Any]) -> str:
    def day(d: int | None) -> str:
        return "n/a" if d is None else str(d)

    def since(key: str) -> str:
        n = t["days_from_drift"][key]
        return "n/a" if n is None else f"{n:+d}"

    def recall(r: dict[str, Any] | None) -> str:
        if r is None:
            return "n/a"
        v = "NA" if r["value"] is None else f"{r['value']:.3f}"
        return f"{v} (v{r['version']}, sim-day {r['day']}, {r['labels']} labels)"

    b, f, rel, v2 = t["first_breach"], t["finding"], t["release"], t["v2"]
    rows = [
        ("drift starts", day(t["drift_start_day"]), "+0", "structuring"),
        ("first HIGH breach", day(b and b["day"]), since("first_breach"), b and b["metric"]),
        ("finding opened", day(f and f["open_day"]), since("finding"), f and f"#{f['id']}"),
        ("request released", day(rel and rel["day"]), since("release"), rel and rel["condition"]),
        (
            "v2 submitted",
            day(v2["submitted_day"]),
            since("submitted"),
            v2["version"] and f"v{v2['version']}",
        ),
        ("v2 shadow", day(v2["shadow_day"]), since("shadow"), ""),
        ("v2 champion", day(v2["champion_day"]), since("champion"), "hot swap"),
    ]
    lines = [f"{'step':<20}{'sim-day':>8}{'from drift':>12}  detail"]
    lines += [f"{s:<20}{d:>8}{n:>12}  {x or ''}" for s, d, n, x in rows]
    er = t["early_recall"]
    lines.append(f"early recall before the swap: {recall(er['before_swap'])}")
    lines.append(f"early recall after the swap:  {recall(er['after_swap'])}")
    lines.append(er["lift"]["reason"])
    c = t["shadow_comparison"]
    if c:
        ce = c["early_recall"]

        def na(v: float | None) -> str:
            return "NA" if v is None else f"{v:.3f}"

        psi = c["score_psi"]["value"]
        lines.append(
            f"shadow comparison over {c['sim_days']} sim-days: agreement {c['agreement']:.4f}, "
            f"score PSI {'NA' if psi is None else f'{psi:.3f}'}, early recall champion "
            f"{na(ce['champion'])}, challenger {na(ce['challenger'])} ({ce['labels']} labels)"
        )
    h = t["honesty"]
    if h:
        for k in ("before", "after"):
            r = h[k]
            v = "n/a" if r["recall"] is None else f"{r['recall']:.3f}"
            lines.append(
                f"ground truth, structuring recall {k} the swap (days {r['days'][0]}-"
                f"{r['days'][1]}): {v} ({r['held']} of {r['payments']}) [{r['note']}]"
            )
    if t["planted"]:
        lines.append(
            "PLANTED: the HIGH finding was opened by hand, not by the monitor (smoke only)"
        )
    return "\n".join(lines)


# -- the run --------------------------------------------------------------------------------------


def sh(*cmd: str, env: dict[str, str] | None = None, quiet: bool = False) -> str:
    """Run a command, echo it and its output, and return its stdout; raise on failure."""
    print(f"$ {' '.join(cmd)}", flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True, env=env and os.environ | env)
    if p.stdout and not quiet:
        print(p.stdout.rstrip(), flush=True)
    if p.returncode != 0:
        print(p.stderr.rstrip()[-4000:], file=sys.stderr)
        raise DemoError(f"step failed (exit {p.returncode}): {' '.join(cmd)}")
    return p.stdout


class Demo:
    def __init__(self, config: Path, smoke: bool) -> None:
        self.settings = Settings()  # type: ignore[call-arg]
        self.engine = create_engine(self.settings.database_url)
        self.smoke = smoke
        self.config = config
        self.id = f"{'smoke' if smoke else 'full'}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
        self.out = self.settings.rg_reports_dir / "demo" / self.id
        self.artifacts = Path("data/demo") / self.id / "artifacts"
        self.dev = self.settings.rg_developer_identity
        self.validator = self.settings.rg_validator_identity
        self.produced = 0
        self.steps: dict[str, int | None] = {"submitted": None, "shadow": None, "champion": None}
        self.v2: int | None = None
        self.shadow: dict[str, Any] | None = None  # compare-shadow's summary

    def q(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(text(sql), params)]

    def world(self) -> Path:
        raw = yaml.safe_load(self.config.read_text())
        if self.smoke:
            raw["days"] = SMOKE["days"]
            for key in ("retail", "business", "new_accounts_per_day"):
                raw["accounts"][key] *= SMOKE["scale"]
            raw["fraud"]["mule_rings"] *= SMOKE["scale"]
            raw["drift"].update(
                start_day=SMOKE["drift_start"],
                extra_proceeds_per_day=SMOKE["extra_proceeds_per_day"],
            )
            path = Path("data/demo/smoke.yaml")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(yaml.safe_dump(raw, sort_keys=False))
            run_dir = self.settings.rg_runs_dir / "demo-smoke"
        else:
            path, run_dir = self.config, self.settings.rg_runs_dir / "full"
        want = hashlib.sha256(load_config(path).model_dump_json().encode()).hexdigest()
        manifest = run_dir / "manifest.json"
        if manifest.exists() and json.loads(manifest.read_text())["config_sha256"] == want:
            print(f"world: reusing {run_dir} (same config hash)")
        else:
            sh("rg-sim", "generate", "--config", str(path), "--out", str(run_dir))
        self.raw = raw
        return run_dir

    def await_scorer(self, line: str, before: int) -> None:
        for _ in range(90):
            if self.scorer_lines(line) > before:
                print(f"scorer log: {line}", flush=True)
                return
            time.sleep(1)
        raise DemoError(f'the scorer did not log "{line}" within 90 s')

    def scorer_lines(self, line: str) -> int:
        logs = subprocess.run(
            [*COMPOSE, "logs", "--no-log-prefix", "scorer"], capture_output=True, text=True
        ).stdout
        return logs.count(line)

    def gate(self, version: int, mode: str) -> None:
        """As the validator: validate, approve and promote a SUBMITTED version."""
        as_v = ("rg-wb", "--as", self.validator)
        out = sh(*as_v, "validate", MODEL, str(version))
        if "result: PASS" not in out.splitlines():
            raise DemoError(f"v{version}'s validation did not pass")
        meta = self.q(
            "SELECT meta FROM model_versions v JOIN models m ON m.id = v.model_id "
            "WHERE m.name = :n AND v.version = :v",
            n=MODEL,
            v=version,
        )[0]["meta"]
        due = meta["label_as_of_day"] + TIER_RULES[1].revalidate_days
        sh(
            *as_v,
            "approve",
            MODEL,
            str(version),
            "--conditions",
            f"Daily monitoring (Tier 1); revalidate by sim-day {due}.",
        )
        self.promote(version, mode)

    def promote(self, version: int, mode: str) -> None:
        line = f"{mode} is now {MODEL} v{version}"
        before = self.scorer_lines(line)
        sh("rg-wb", "--as", self.validator, "promote", MODEL, str(version), "--mode", mode)
        self.await_scorer(line, before)

    def replay(self, run_dir: Path, first: int, last: int) -> None:
        r = json.loads(
            sh(
                "rg-sim",
                "replay",
                "--run",
                str(run_dir),
                "--from-day",
                str(first),
                "--to-day",
                str(last),
                "--speed",
                "max",
                quiet=True,
            )
        )
        counts = day_counts(run_dir)
        want = sum(counts.get(d, 0) for d in range(first, last + 1))
        if r["errors"] or r["produced"] != want:
            raise DemoError(
                f"replay of days {first}-{last}: produced {r['produced']} of {want}, "
                f"{r['errors']} errors"
            )
        self.produced += r["produced"]
        self.await_logs(
            first, last, {d: counts.get(d, 0) for d in range(first, last + 1)}, r["labels_produced"]
        )
        print(
            f"days {first}-{last}: {r['produced']} payments and {r['labels_produced']} labels "
            f"replayed and logged by the monitor",
            flush=True,
        )

    def await_logs(self, first: int, last: int, want: dict[int, int], labels: int) -> None:
        """Until decision_log + dlq_log hold every payment of each day and label_log every label,
        checked by SQL; fails after WAIT_S seconds without a new row."""
        seen, idle_since = -1, time.monotonic()
        while True:
            got = {d: 0 for d in want}
            for sql in (
                "SELECT sim_day, count(DISTINCT uetr) n FROM decision_log "
                "WHERE sim_day BETWEEN :a AND :b GROUP BY sim_day",
                "SELECT sim_day, count(*) n FROM dlq_log "
                "WHERE sim_day BETWEEN :a AND :b GROUP BY sim_day",
            ):
                for r in self.q(sql, a=first, b=last):
                    got[r["sim_day"]] += r["n"]
            have = self.q(
                "SELECT count(*) n FROM label_log WHERE label_sim_day BETWEEN :a AND :b",
                a=first,
                b=last,
            )[0]["n"]
            if got == want and have == labels:
                return
            total = sum(got.values()) + have
            if total != seen:
                seen, idle_since = total, time.monotonic()
            elif time.monotonic() - idle_since > WAIT_S:
                short = {d: (got[d], want[d]) for d in want if got[d] != want[d]}
                raise DemoError(
                    f"the monitor logged no new row for {WAIT_S} s; days short "
                    f"(logged, replayed): {short}; labels {have} of {labels}"
                )
            time.sleep(1)

    def worker(self, run_dir: Path, day: int) -> None:
        """rg-train worker --once until it has nothing more to do today: a release is followed
        by training on the same sim day."""
        while True:
            out = sh(
                "rg-train",
                "worker",
                "--run",
                str(run_dir),
                "--once",
                "--sim-day",
                str(day),
                "--artifacts",
                str(self.artifacts),
                quiet=True,
            ).split()
            result = out[-1] if out else ""
            print(f"worker: {result}", flush=True)
            if result == "failed":
                raise DemoError(f"the retrain worker failed on sim-day {day}")
            if not result.startswith("released:"):
                return

    def day(self, run_dir: Path, d: int, live_start: int) -> None:
        self.replay(run_dir, d, d)
        sh("rg-monitor", "close-day", str(d), "--live-start-day", str(live_start))
        self.worker(run_dir, d)
        for f in self.q(
            "SELECT id, severity, metric, feature FROM findings "
            "WHERE source = 'MONITORING' AND first_sim_day = :d",
            d=d,
        ):
            feature = f" ({f['feature']})" if f["feature"] else ""
            print(f"finding #{f['id']} opened: {f['severity']} {f['metric']}{feature}")
        for r in self.q(
            "SELECT id, status, released_sim_day, release_reason FROM retrain_requests "
            "WHERE requested_sim_day = :d OR released_sim_day = :d",
            d=d,
        ):
            print(
                f"retrain request #{r['id']}: {r['status']}"
                + (f", released by {r['release_reason']}" if r["released_sim_day"] else "")
            )
        submitted = self.q(
            "SELECT v.version FROM model_versions v JOIN models m "
            "ON m.id = v.model_id WHERE m.name = :n AND v.status = 'SUBMITTED'",
            n=MODEL,
        )
        if submitted and self.v2 is None:
            self.v2 = submitted[0]["version"]
            self.steps["submitted"] = d
            print(f"== sim-day {d}: v{self.v2} SUBMITTED by the worker; validate, approve, shadow")
            self.gate(self.v2, "shadow")
            self.steps["shadow"] = d
        elif self.v2 is not None and self.steps["shadow"] and not self.steps["champion"]:
            closed = self.q(
                "SELECT count(*) n FROM monitoring_runs r JOIN model_versions v "
                "ON v.id = r.version_id JOIN models m ON m.id = v.model_id "
                "WHERE m.name = :n AND v.version = :v AND r.mode = 'SHADOW'",
                n=MODEL,
                v=self.v2,
            )[0]["n"]
            if closed >= SHADOW_DAYS:
                print(f"== sim-day {d}: v{self.v2} has {closed} closed shadow days; compare")
                out = sh(
                    "rg-wb",
                    "--as",
                    self.validator,
                    "compare-shadow",
                    MODEL,
                    str(self.v2),
                    quiet=True,
                ).splitlines()
                summary = json.loads("\n".join(out[:-1]))
                summary.pop("top_disagreements", None)
                print(json.dumps(summary, indent=2))
                self.shadow = summary
                if summary["sim_days"] < SHADOW_DAYS:
                    raise DemoError(f"compare-shadow covered {summary['sim_days']} sim-days")
                self.promote(self.v2, "champion")
                self.steps["champion"] = d

    def swap_gaps(self, run_id: str, swap: int, run_dir: Path) -> dict[str, Any]:
        """rg-load collect's summary and gap block for the swap day and the day after."""
        start = run_start_ms(run_dir)
        counts = day_counts(run_dir)
        window = (start + (swap - 1) * DAY_MS, start + (swap + 1) * DAY_MS)
        expect = counts.get(swap, 0) + counts.get(swap + 1, 0)
        c = collect(self.settings.rg_kafka_bootstrap, run_id, expect, 15, 3600, window_ms=window)
        g = c["gaps"]
        print(
            f"days {swap}-{swap + 1}: {c['decisions_total']} decisions for {expect} payments, "
            f"lost {c['lost']}, duplicates {c['duplicate_decisions']}, by model version "
            f"{g['by_model_version']}, rules-only between models "
            f"{g['rules_only_between_models']}"
        )
        return c

    def run(self) -> dict[str, Any]:
        started = time.monotonic()
        print("Synthetic data. Portfolio project. Not a real bank model.")
        if self.q("SELECT count(*) n FROM model_versions")[0]["n"]:
            raise DemoError("the inventory isn't empty: run make inventory-reset kafka-reset up")
        run_dir = self.world()
        days = int(self.raw["days"])
        drift = self.raw["drift"]
        live = SMOKE["live_start"] if self.smoke else LIVE_START_DAY
        if self.smoke:
            print(f"SMOKE: {run_dir}, {days} days, drift {drift}, live start {live}")

        print(f"\n== 1. Train v1 as of sim-day {live} as {self.dev}; gate it as {self.validator}")
        sh(
            "rg-train",
            "run",
            "--run",
            str(run_dir),
            "--as-of-day",
            str(live),
            "--artifacts",
            str(self.artifacts),
            # v1 keeps v1 features; the worker's challenger trains on v2 (ADR-014).
            "--feature-spec",
            "v1",
        )
        sh(
            "rg-wb",
            "--as",
            self.dev,
            "model",
            "register",
            "--name",
            MODEL,
            "--purpose",
            "Hold or block suspected fraud on simulated instant payments",
            "--materiality",
            "HIGH",
            "--complexity",
            "HIGH",
        )
        sh("rg-train", "submit", str(self.artifacts / "v1"))
        self.gate(1, "champion")  # the first-model exemption

        print(f"\n== 2. The monitor with RG_MONITOR_AUTO_CLOSE=0; replay days 1-{live - 1}")
        sh(
            *COMPOSE,
            "up",
            "-d",
            "--wait",
            "--no-deps",
            "monitor",
            env={"RG_MONITOR_AUTO_CLOSE": "0"},
        )
        flag = sh(*COMPOSE, "exec", "-T", "monitor", "printenv", "RG_MONITOR_AUTO_CLOSE").strip()
        if flag != "0":
            raise DemoError(f"the monitor runs with RG_MONITOR_AUTO_CLOSE={flag}, not 0")
        # A few days at a time: at --speed max the whole warm-up outran the scorer and hop-1's
        # 1 GiB retention dropped unread records (PROGRESS Open 22).
        for first in range(1, live, WARMUP_CHUNK_DAYS):
            self.replay(run_dir, first, min(first + WARMUP_CHUNK_DAYS - 1, live - 1))

        print(f"\n== 3. Days {live}-{days}, one at a time")
        failed = None
        try:
            for d in range(live, days + 1):
                print(f"\n-- sim-day {d} ({round(time.monotonic() - started)} s)", flush=True)
                self.day(run_dir, d, live)
        except DemoError as e:  # still write the timeline so far: a full run takes hours
            failed = f"sim-day {d}: {e}"

        swap = self.steps["champion"]
        gaps = None
        honesty = None
        if failed is None and swap is not None and self.v2 is not None:
            print("\n== 4. The decisions across the swap, and the ground truth")
            c = self.swap_gaps(run_dir.name, swap, run_dir)
            gaps = c["gaps"] | {k: c[k] for k in ("lost", "duplicate_decisions", "timed_out")}

            def decided(v: int, a: int, b: int) -> Any:
                rows = self.q(
                    "SELECT uetr, decision FROM decision_log WHERE model_version = :v "
                    "AND sim_day BETWEEN :a AND :b",
                    v=v,
                    a=a,
                    b=b,
                )
                return pl.DataFrame(rows, schema={"uetr": pl.String, "decision": pl.String})

            start = int(drift["start_day"])
            honesty = {
                "before": structuring_recall(run_dir, decided(1, start, swap), (start, swap)),
                "after": structuring_recall(
                    run_dir, decided(self.v2, swap + 1, days), (swap + 1, days)
                ),
            }
        runs = self.q(
            "SELECT r.sim_day, v.version, r.mode, r.metrics, r.breaches FROM "
            "monitoring_runs r JOIN model_versions v ON v.id = r.version_id"
        )
        findings = self.q(
            "SELECT f.id, f.severity, f.metric, f.first_sim_day, v.version FROM "
            "findings f JOIN model_versions v ON v.id = f.version_id "
            "WHERE f.source = 'MONITORING'"
        )
        requests = self.q(
            "SELECT q.id, q.reason_finding_id, q.breach_sim_day, "
            "q.released_sim_day, q.release_reason, v.version AS result_version "
            "FROM retrain_requests q LEFT JOIN model_versions v "
            "ON v.id = q.result_version_id"
        )
        t = build_timeline(
            drift_start=int(drift["start_day"]),
            runs=runs,
            findings=findings,
            requests=requests,
            steps=self.steps,
            honesty=honesty,
            gaps=gaps,
            planted=False,
            shadow=self.shadow,
        )
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        t |= {
            "note": NOTE,
            "mode": "smoke" if self.smoke else "full",
            "world": {
                "config": str(self.config),
                "run_dir": str(run_dir),
                "seed": self.raw["seed"],
                "days": days,
                "drift": drift,
                "live_start_day": live,
            },
            "commit": commit,
            "hardware": hwinfo(),
            "payments_replayed": self.produced,
            "wall_s": round(time.monotonic() - started),
            "failed": failed,
        }
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "timeline.json").write_text(json.dumps(t, indent=2, default=str) + "\n")
        print(
            f"\n== Timeline ({NOTE} Commit {commit}; world seed {self.raw['seed']}, "
            f"{days} days, drift {drift})"
        )
        print(timeline_table(t))
        print(f"wall time {t['wall_s']} s; {self.out / 'timeline.json'}")
        if failed:
            raise DemoError(failed)
        return t


def verdict(t: dict[str, Any], *, smoke: bool) -> list[str]:
    """Why the demo failed, or nothing. Full mode also fails unless v2 lifted early recall (A10);
    smoke only prints that comparison."""
    why = []
    if not smoke and not t["early_recall"]["lift"]["lifted"]:
        why.append(t["early_recall"]["lift"]["reason"])
    if t["finding"] is None:
        why.append("no HIGH finding opened")
    if t["v2"]["champion_day"] is None:
        why.append("v2 was never promoted to champion")
    g = t["gaps"]
    want = {"1", str(t["v2"]["version"])}
    if g and (
        g["lost"]
        or g["duplicate_decisions"]
        or g["timed_out"]
        or g["rules_only_between_models"]
        or set(g["by_model_version"]) != want
    ):
        why.append(
            f"the decisions across the swap are not one per payment from {sorted(want)}: {g}"
        )
    return why


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help="the 111-day dev-sized world")
    args = parser.parse_args()
    try:
        t = Demo(args.config, args.smoke).run()
    except DemoError as e:
        sys.exit(f"DEMO FAILED: {e}")
    if why := verdict(t, smoke=args.smoke):
        sys.exit("DEMO FAILED: " + "; ".join(why))
    print("Demo passed.")


if __name__ == "__main__":
    main()
