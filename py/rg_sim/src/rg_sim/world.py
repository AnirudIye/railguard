"""Builds a synthetic world one sim day at a time (spec 7.3, 7.4; plan D7).

Each day: draw normal payments (and, from M2 Task 3, fraud chains that may land on later days)
into day buckets, take today's bucket, update balances, format the pacs.008 fields, and write
the day as its own Parquet part. The parts are then streamed into one payments.parquet, so
memory stays bounded at full scale. Every draw comes from one seeded generator, in a fixed order.
"""

import hashlib
import json
import platform
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_common.rules import amount_threshold, load_rules
from rg_sim.behaviour import DAY_MS, EVENT_SCHEMA, PayeeState, normal_payments
from rg_sim.config import SimConfig
from rg_sim.injectors.app_scam import app_incidents
from rg_sim.injectors.ato import ato_incidents
from rg_sim.injectors.mule import IncidentLog, build_rings
from rg_sim.injectors.structuring import extra_proceeds, recruit_structuring_rings
from rg_sim.labels import LABEL_SCHEMA, draw_labels
from rg_sim.population import Population, build_population

PAYMENT_EVENT_COLUMNS = [
    "uetr",
    "msg_id",
    "end_to_end_id",
    "instr_id",
    "tx_id",
    "created_at",
    "amount_cents",
    "currency",
    "debtor_account",
    "debtor_agent",
    "debtor_name",
    "creditor_account",
    "creditor_agent",
    "creditor_name",
    "remittance_text",
]
GROUND_TRUTH_COLUMNS = ["gt_is_fraud", "gt_fraud_type", "gt_scenario_id", "gt_payment_type"]
R001_AMOUNT_CENTS = amount_threshold(load_rules(), "R001")  # structuring hides under it
GT_SCHEMA = {"gt_is_fraud": pl.Boolean, "gt_fraud_type": pl.String, "gt_scenario_id": pl.String}


class DayBuckets:
    """Events waiting for their sim day; anything outside the run's days is dropped."""

    def __init__(self, start_ms: int, days: int) -> None:
        self.start_ms = start_ms
        self.days = days
        self._frames: dict[int, list[pl.DataFrame]] = {d: [] for d in range(days)}

    def add(self, frame: pl.DataFrame) -> None:
        if frame.height == 0:
            return
        frame = frame.with_columns(_day=(pl.col("event_ms") - self.start_ms) // DAY_MS).filter(
            (pl.col("_day") >= 0) & (pl.col("_day") < self.days)
        )
        for (day,), part in frame.partition_by("_day", as_dict=True, maintain_order=True).items():
            self._frames[int(day)].append(part.drop("_day"))

    def pop(self, day: int) -> pl.DataFrame:
        frames = self._frames.pop(day, [])
        return pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()


def apply_day(
    balances: npt.NDArray[np.int64],
    payer: npt.NDArray[np.int64],
    payee: npt.NDArray[np.int64],
    amount_cents: npt.NDArray[np.int64],
) -> npt.NDArray[np.int64]:
    """Balances after a day's payments, floored at zero (approximate balances, spec 7.3)."""
    after = balances.copy()
    np.subtract.at(after, payer, amount_cents)
    np.add.at(after, payee, amount_cents)
    return np.maximum(after, 0)


def _finalise(
    events: pl.DataFrame, pop: Population, rng: np.random.Generator, offset: int
) -> pl.DataFrame:
    """The day's events as payment_event rows plus ground truth, sorted by (created_at, uetr)."""
    m = events.height
    uetr_bytes = rng.integers(0, 256, size=(m, 16), dtype=np.uint8)
    uetr_bytes[:, 6] = (uetr_bytes[:, 6] & 0x0F) | 0x40  # UUID version 4
    uetr_bytes[:, 8] = (uetr_bytes[:, 8] & 0x3F) | 0x80  # RFC 4122 variant
    hexed = pl.col("_hex")
    frame = (
        events.with_columns(
            _hex=pl.Series(np.frombuffer(uetr_bytes.tobytes().hex().encode(), "S32").astype(str))
        )
        .with_columns(
            uetr=pl.concat_str(
                [hexed.str.slice(i, w) for i, w in ((0, 8), (8, 4), (12, 4), (16, 4), (20, 12))],
                separator="-",
            ),
            created_at=pl.from_epoch("event_ms", time_unit="ms").dt.strftime(
                "%Y-%m-%dT%H:%M:%S%.3fZ"
            ),
        )
        .sort("created_at", "uetr")
        .with_row_index("_seq", offset=offset + 1)
    )
    payer = frame["payer"].to_numpy()
    payee = frame["payee"].to_numpy()
    seq = pl.col("_seq").cast(pl.String)
    return frame.with_columns(
        msg_id=pl.concat_str(
            [
                pl.lit("RGSIM-"),
                pl.col("created_at").str.slice(0, 10).str.replace_all("-", ""),
                pl.lit("-"),
                seq.str.zfill(8),
            ]
        ),
        end_to_end_id=pl.lit("E2E-") + seq.str.zfill(10),
        instr_id=pl.lit("INSTR-") + seq.str.zfill(10),
        tx_id=pl.lit("TX-") + seq.str.zfill(10),
        currency=pl.lit("CAD"),
        debtor_account=pl.Series(pop.account_id[payer]),
        debtor_agent=pl.Series(pop.institution[payer].astype(str)),
        debtor_name=pl.Series(pop.name[payer]),
        creditor_account=pl.Series(pop.account_id[payee]),
        creditor_agent=pl.Series(pop.institution[payee].astype(str)),
        creditor_name=pl.Series(pop.name[payee]),
        remittance_text=pl.col("remit"),
        gt_payment_type=pl.col("payment_type"),
    ).select(PAYMENT_EVENT_COLUMNS + GROUND_TRUTH_COLUMNS)


def _with_normal_ground_truth(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.with_columns(
        gt_is_fraud=pl.lit(False),
        gt_fraud_type=pl.lit(None, pl.String),
        gt_scenario_id=pl.lit(None, pl.String),
    )


def build(config: SimConfig, out_dir: Path) -> dict[str, Any]:
    """Write accounts.parquet, payments.parquet and manifest.json; return the manifest."""
    started = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(config.seed)
    pop = build_population(config, rng)
    state = PayeeState.initial(pop)
    rings = build_rings(pop, rng, config)
    structuring_rings = recruit_structuring_rings(pop, rings, rng, config)
    log = IncidentLog()
    tz = ZoneInfo(config.behaviour.timezone_for_diurnal)
    start_ms = int(config.start.timestamp() * 1000)
    buckets = DayBuckets(start_ms, config.days)
    balances = pop.opening_balance_cents.copy()
    parts = out_dir / "parts"
    shutil.rmtree(parts, ignore_errors=True)  # day files an interrupted run left behind
    parts.mkdir()
    rows = 0
    labels: list[pl.DataFrame] = []
    for day in range(config.days):
        buckets.add(_with_normal_ground_truth(normal_payments(day, pop, rng, config, state, tz)))
        # From drift.start_day (1-based) on, new proceeds go to the structuring rings (spec 7.7).
        drifting = bool(structuring_rings) and day >= config.drift.start_day - 1
        active = structuring_rings if drifting else rings
        buckets.add(
            ato_incidents(day, pop, balances, active, rng, config, tz, log, R001_AMOUNT_CENTS)
        )
        buckets.add(app_incidents(day, pop, active, rng, config, tz, log, R001_AMOUNT_CENTS))
        if drifting:
            buckets.add(
                extra_proceeds(
                    day, pop, rings, structuring_rings, rng, config, log, R001_AMOUNT_CENTS
                )
            )
        events = buckets.pop(day)
        if events.height == 0:
            events = pl.DataFrame(schema=EVENT_SCHEMA | GT_SCHEMA)
        balances = apply_day(
            balances,
            events["payer"].to_numpy(),
            events["payee"].to_numpy(),
            events["amount_cents"].to_numpy(),
        )
        frame = _finalise(events, pop, rng, rows)
        # Labels only for payments that exist, so a chain cut at the run's end leaves no orphan.
        fraud = frame.filter(pl.col("gt_is_fraud")).select(
            "uetr",
            "gt_fraud_type",
            event_ms=pl.col("created_at")
            .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
            .dt.epoch("ms"),
        )
        labels.append(draw_labels(fraud, rng, config))
        frame.write_parquet(parts / f"day-{day:03d}.parquet", compression="zstd")
        rows += frame.height
    day_files = sorted(parts.glob("day-*.parquet"))
    pl.scan_parquet(day_files).sink_parquet(out_dir / "payments.parquet", compression="zstd")
    shutil.rmtree(parts)
    all_labels = pl.concat(labels) if labels else pl.DataFrame(schema=LABEL_SCHEMA)
    all_labels.sort("labelled_at", "uetr").write_parquet(
        out_dir / "labels.parquet", compression="zstd"
    )

    ring_of = np.full(pop.n, -1, dtype=np.int64)
    for ring in rings + structuring_rings:
        ring_of[ring.members] = ring.ring_id
    compromised = np.full(pop.n, -1, dtype=np.int64)
    for account, at_ms in log.compromised_at.items():
        compromised[account] = at_ms
    pl.DataFrame(
        {
            "account_id": pop.account_id,
            "institution": pop.institution.astype(str),
            "account_type": np.where(pop.is_business, "business", "retail"),
            "name": pop.name,
            "open_day": pop.open_day,
            "is_mule": ring_of >= 0,
            "mule_ring_id": pl.Series(ring_of).replace(-1, None),
            "compromised_at": pl.from_epoch(
                pl.Series(compromised).replace(-1, None), time_unit="ms"
            ).dt.strftime("%Y-%m-%dT%H:%M:%S%.3fZ"),
        }
    ).write_parquet(out_dir / "accounts.parquet", compression="zstd")

    manifest = {
        "run_id": out_dir.name,
        "config_sha256": hashlib.sha256(config.model_dump_json().encode()).hexdigest(),
        "seed": config.seed,
        "start": config.start.isoformat(),
        "days": config.days,
        "library_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "polars": pl.__version__,
        },
        "git_commit": _git_commit(),
        "counts": {
            "accounts": pop.n,
            "accounts_by_type": {
                "retail": int((~pop.is_business).sum()),
                "business": int(pop.is_business.sum()),
            },
            "payments": rows,
            "labels": all_labels.height,
        },
        "fraud": _fraud_summary(out_dir, all_labels, log),
        "mule_rings": {
            "count": len(rings) + len(structuring_rings),
            "structuring_count": len(structuring_rings),
            "sizes": [len(r.members) for r in rings + structuring_rings],
        },
        "files": {
            f: hashlib.sha256((out_dir / f).read_bytes()).hexdigest()
            for f in ("accounts.parquet", "labels.parquet", "payments.parquet")
        },
    }
    # Timing varies run to run, so it lives apart from the deterministic file hashes.
    manifest["timing"] = {"generation_seconds": round(time.perf_counter() - started, 2)}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    (out_dir / "config.json").write_text(config.model_dump_json(indent=2) + "\n")
    return manifest


def _fraud_summary(out_dir: Path, labels: pl.DataFrame, log: IncidentLog) -> dict[str, Any]:
    """Ground-truth fraud counts for the manifest and the data report (rg_sim only, spec 7.4)."""
    by_type = dict(
        pl.scan_parquet(out_dir / "payments.parquet")
        .filter(pl.col("gt_is_fraud"))
        .group_by("gt_fraud_type")
        .len()
        .collect()
        .iter_rows()
    )
    reported = dict(labels.group_by("fraud_type").len().iter_rows())
    return {
        "incidents_by_type": {"ATO": log.counts["ATO"], "APP_SCAM": log.counts["APP_SCAM"]}
        | ({"STRUCTURING": log.counts["STRUCTURING"]} if log.counts["STRUCTURING"] else {}),
        "payments_by_type": by_type,
        "reported_share_by_type": {k: reported.get(k, 0) / n for k, n in by_type.items()},
    }


def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
