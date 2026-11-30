"""rg-sim generate: a deterministic synthetic world of ordinary retail payments.

M1 minimal world (spec 14 M1): retail accounts paying a fixed set of payees, no fraud.
M2 replaces it with the full behaviour, injectors and labels of spec 7.3-7.7.
"""

import hashlib
import json
import platform
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from rg_sim.config import SimConfig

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
GROUND_TRUTH_COLUMNS = ["gt_is_fraud", "gt_fraud_type", "gt_scenario_id"]

# Relative payment activity by local hour 0-23: quiet overnight, peaks at lunch and early evening.
DIURNAL = np.array(
    [1.0, 0.6, 0.4, 0.3, 0.3, 0.5, 1.5, 3.0, 5.0, 6.0, 6.5, 7.5]
    + [9.0, 8.0, 6.5, 6.0, 6.5, 7.5, 9.0, 8.5, 7.0, 5.0, 3.5, 2.0]
)
REMITTANCE = ["DINNER", "RENT SHARE", "GIFT", "TICKETS", "GROCERIES", None]
MAX_PAYEES = 8
ONE_OFF_SHARE = 0.003  # share of payments that are large one-offs, median $3,000
MS_PER_HOUR = 3_600_000


def generate(config: SimConfig, out_dir: Path) -> dict[str, Any]:
    """Write accounts.parquet, payments.parquet and manifest.json to out_dir; return the manifest.

    The same config always produces byte-identical files (spec 7: determinism).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(config.seed)
    n = config.accounts.retail

    institution = rng.choice(np.array(config.accounts.institutions), size=n)
    account_no = np.arange(1, n + 1)
    account_id = np.array(
        [f"CA-{i}-{a:012d}" for i, a in zip(institution, account_no, strict=True)]
    )
    name = np.array([f"SIM PERSON {a}" for a in account_no])
    payee_count = rng.integers(3, MAX_PAYEES + 1, size=n)
    payees = rng.integers(0, n - 1, size=(n, MAX_PAYEES))
    payees += payees >= np.arange(n)[:, None]  # shift past self, so nobody pays themselves
    amount_mu = rng.normal(np.log(8_000), 0.6, size=n)  # median about $80
    amount_sigma = rng.uniform(0.3, 0.9, size=n)

    tz = ZoneInfo(config.behaviour.timezone_for_diurnal)
    start_ms = int(config.start.timestamp() * 1000)
    days = []
    for day in range(config.days):
        payer = np.repeat(
            np.arange(n), rng.poisson(config.behaviour.retail_payments_per_day_mean, size=n)
        )
        m = payer.size
        payee = payees[payer, rng.integers(0, payee_count[payer])]
        amount = np.maximum(
            100, np.rint(np.exp(rng.normal(amount_mu[payer], amount_sigma[payer])))
        ).astype(np.int64)
        one_off = rng.random(m) < ONE_OFF_SHARE  # occasional large payments (spec 7.3)
        amount[one_off] = np.maximum(
            100, np.rint(np.exp(rng.normal(np.log(300_000), 1.0, size=int(one_off.sum()))))
        ).astype(np.int64)
        day_start = config.start + timedelta(days=day)
        # Weight each UTC hour by the diurnal curve at its local hour, so DST is handled and
        # every event stays inside its UTC sim-day.
        weight = np.array(
            [DIURNAL[(day_start + timedelta(hours=h)).astimezone(tz).hour] for h in range(24)]
        )
        utc_hour = rng.choice(24, size=m, p=weight / weight.sum())
        event_ms = (
            start_ms
            + day * 24 * MS_PER_HOUR
            + utc_hour * MS_PER_HOUR
            + rng.integers(0, MS_PER_HOUR, size=m)
        )
        uetr_bytes = rng.integers(0, 256, size=(m, 16), dtype=np.uint8)
        uetr_bytes[:, 6] = (uetr_bytes[:, 6] & 0x0F) | 0x40  # UUID version 4
        uetr_bytes[:, 8] = (uetr_bytes[:, 8] & 0x3F) | 0x80  # RFC 4122 variant
        days.append(
            pl.DataFrame(
                {
                    "event_ms": event_ms,
                    "payer": payer,
                    "payee": payee,
                    "amount_cents": amount,
                    "uetr_hex": np.frombuffer(uetr_bytes.tobytes().hex().encode(), "S32").astype(
                        str
                    ),
                    "remit": rng.integers(0, len(REMITTANCE), size=m),
                }
            )
        )

    hexed = pl.col("uetr_hex")
    payments = (
        pl.concat(days)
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
        .with_row_index("seq", offset=1)
    )
    payer_idx = payments["payer"].to_numpy()
    payee_idx = payments["payee"].to_numpy()
    seq = pl.col("seq").cast(pl.String)
    payments = payments.with_columns(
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
        debtor_account=pl.Series(account_id[payer_idx]),
        debtor_agent=pl.Series(institution[payer_idx].astype(str)),
        debtor_name=pl.Series(name[payer_idx]),
        creditor_account=pl.Series(account_id[payee_idx]),
        creditor_agent=pl.Series(institution[payee_idx].astype(str)),
        creditor_name=pl.Series(name[payee_idx]),
        remittance_text=pl.col("remit").replace_strict(
            list(range(len(REMITTANCE))), REMITTANCE, return_dtype=pl.String
        ),
        gt_is_fraud=pl.lit(False),
        gt_fraud_type=pl.lit(None, dtype=pl.String),
        gt_scenario_id=pl.lit(None, dtype=pl.String),
    ).select(PAYMENT_EVENT_COLUMNS + GROUND_TRUTH_COLUMNS)

    accounts = pl.DataFrame(
        {
            "account_id": account_id,
            "institution": institution.astype(str),
            "account_type": ["retail"] * n,
            "name": name,
        }
    ).with_columns(
        is_mule=pl.lit(False),
        mule_ring_id=pl.lit(None, dtype=pl.Int64),
        compromised_at=pl.lit(None, dtype=pl.String),
    )

    for frame, file in ((accounts, "accounts.parquet"), (payments, "payments.parquet")):
        frame.write_parquet(out_dir / file, compression="zstd")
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
        "counts": {"accounts": n, "payments": payments.height},
        "files": {
            f: hashlib.sha256((out_dir / f).read_bytes()).hexdigest()
            for f in ("accounts.parquet", "payments.parquet")
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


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
