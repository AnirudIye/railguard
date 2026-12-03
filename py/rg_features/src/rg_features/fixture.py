"""Parity fixtures for the online features (spec 8.3, M4 plan D3).

A fixture is payments exactly as the scorer receives them (pacs.008 XML, keyed by debtor, at
event time) in events.jsonl, and the reference features for exactly those payments in
expected.jsonl. Both sides start cold, so the Java topology can be held to the reference without
any warm-up history. Reads only payment-event columns, never ground truth.
"""

import gzip
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from rg_common.models import PaymentEvent
from rg_common.pacs008 import render_pacs008
from rg_features.offline import TIME_FORMAT
from rg_features.reference import INPUT_COLUMNS, reference_features

EVENT_FIELDS = list(PaymentEvent.model_fields)
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
EDGE_ACCOUNTS = [f"CA-91{i}-00000000077{i}" for i in range(1, 5)]
EDGE_REMITTANCE = [
    None,
    "SAFE ACCOUNT TRANSFER",
    "Straße SAFE",
    "ﬁnance URGENT",
    "Ünïcödé",
    "SAFEWAY 12",
]


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _run_start_ms(run_dir: Path) -> int:
    start = json.loads((run_dir / "manifest.json").read_text())["start"]
    return int(datetime.fromisoformat(start).timestamp() * 1000)


def select_payments(
    run_dir: Path,
    *,
    slice_from_day: int | None = None,
    count: int | None = None,
    accounts: int | None = None,
    seed: int = 0,
) -> pl.DataFrame:
    """Payment events with event_ms, in (event_ms, uetr) order: count consecutive payments from
    sim-day slice_from_day, or every payment touching `accounts` seeded debtor accounts."""
    payments = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .select(EVENT_FIELDS)
        .with_columns(
            event_ms=pl.col("created_at")
            .str.to_datetime(TIME_FORMAT, time_unit="ms", time_zone="UTC")
            .dt.epoch("ms")
        )
        .sort("event_ms", "uetr")
    )
    if slice_from_day is not None:
        first = _run_start_ms(run_dir) + (slice_from_day - 1) * DAY_MS
        return payments.filter(pl.col("event_ms") >= first).head(count or 50_000).collect()
    if accounts is not None:
        pool = payments.select("debtor_account").unique().sort("debtor_account").collect()
        chosen = np.random.default_rng(seed).choice(pool.to_series().to_numpy(), accounts, False)
        touched = pl.col("debtor_account").is_in(chosen.tolist()) | pl.col(
            "creditor_account"
        ).is_in(chosen.tolist())
        return payments.filter(touched).collect()
    raise ValueError("choose a slice (slice_from_day) or an account subset (accounts)")


def edge_stream(after_ms: int) -> list[dict[str, Any]]:
    """Deterministic payments at the feature edges, among four accounts of their own, starting on
    the first midnight after after_ms: equal timestamps, exact 1-hour, 24-hour and 90-day gaps, a
    self-payment, an account first seen as a creditor, and Unicode remittance text."""
    t0 = (after_ms // DAY_MS + 1) * DAY_MS
    a, b, c, d = EDGE_ACCOUNTS
    plan = [  # (ms after t0, debtor, creditor, cents)
        (0, a, b, 10_000), (0, b, c, 8_000), (1, a, a, 1),  # b is first seen as a creditor
        (HOUR_MS - 1, a, b, 12_345), (HOUR_MS, a, b, 99), (HOUR_MS + 1, a, c, 500_000),
        (DAY_MS - 1, a, c, 999_999), (DAY_MS, a, c, 10_000), (DAY_MS, b, d, 10_000),
        (DAY_MS + 1, c, a, 77_700), (2 * DAY_MS, d, d, 5_000),
        (90 * DAY_MS, a, b, 20_000), (90 * DAY_MS + 1, a, b, 20_000),
        (90 * DAY_MS + HOUR_MS, b, a, 300),
    ]  # fmt: skip
    rows = []
    for n, (offset, debtor, creditor, cents) in enumerate(plan, start=1):
        rows.append(
            {
                "uetr": f"00000000-0000-4000-8000-{900_000 + n:012d}",
                "msg_id": f"RGSIM-EDGE-{n:06d}",
                "end_to_end_id": f"E2E-EDGE-{n:06d}",
                "instr_id": f"INSTR-EDGE-{n:06d}",
                "tx_id": f"TX-EDGE-{n:06d}",
                "created_at": _iso(t0 + offset),
                "amount_cents": cents,
                "currency": "CAD",
                "debtor_account": debtor,
                "debtor_agent": debtor[3:6],
                "debtor_name": f"SIM EDGE {debtor[-3:]}",
                "creditor_account": creditor,
                "creditor_agent": creditor[3:6],
                "creditor_name": f"SIM EDGE {creditor[-3:]}",
                "remittance_text": EDGE_REMITTANCE[n % len(EDGE_REMITTANCE)],
                "event_ms": t0 + offset,
            }
        )
    return sorted(rows, key=lambda r: (r["event_ms"], r["uetr"]))


def _write(path: Path, rows: Iterable[dict[str, Any]], gzip_files: bool) -> None:
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    if gzip_files:
        path.with_name(path.name + ".gz").write_bytes(gzip.compress(text, mtime=0))
    else:
        path.write_bytes(text)


def export_fixture(
    run_dir: Path,
    out_dir: Path,
    *,
    slice_from_day: int | None = None,
    count: int | None = None,
    accounts: int | None = None,
    seed: int = 0,
    edges: bool = False,
    gzip_files: bool = False,
) -> dict[str, int]:
    """Write events.jsonl and expected.jsonl (D3) into out_dir; returns the event count."""
    frame = select_payments(
        run_dir, slice_from_day=slice_from_day, count=count, accounts=accounts, seed=seed
    )
    rows = frame.to_dicts()
    if edges:
        rows += edge_stream(after_ms=int(frame["event_ms"].max() or 0))  # type: ignore[arg-type]
    inputs = pl.DataFrame([{k: r[k] for k in INPUT_COLUMNS} for r in rows])
    features = reference_features(inputs)
    out_dir.mkdir(parents=True, exist_ok=True)
    events = (
        {
            "key": r["debtor_account"],
            "event_ms": r["event_ms"],
            "uetr": r["uetr"],
            "xml": render_pacs008(
                PaymentEvent.model_validate({k: r[k] for k in EVENT_FIELDS})
            ).decode("utf-8"),
            "inputs": {k: r[k] for k in INPUT_COLUMNS},
        }
        for r in rows
    )
    _write(out_dir / "events.jsonl", events, gzip_files)
    expected = ({"uetr": row[0], "features": list(row[1:])} for row in features.rows())
    _write(out_dir / "expected.jsonl", expected, gzip_files)
    return {"events": len(rows)}
