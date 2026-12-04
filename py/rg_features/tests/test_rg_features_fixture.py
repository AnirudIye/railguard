"""Parity fixtures for the online features (spec 8.3, M4 plan D3)."""

import gzip
import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from rg_common.models import PaymentEvent
from rg_common.pacs008 import xsd_validate
from rg_features.fixture import edge_stream, export_fixture
from rg_features.reference import reference_features

DAY = 86_400_000
SMALL = Path(__file__).parents[3] / "java/scorer/src/test/resources/fixtures/parity-small"


def lines(path: Path) -> list[dict[str, Any]]:
    opener: Any = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_export_matches_the_reference_on_exactly_those_events(
    dev_run: Path, tmp_path: Path
) -> None:
    counts = export_fixture(dev_run, tmp_path, accounts=5, seed=1, edges=True)
    events = lines(tmp_path / "events.jsonl")
    expected = lines(tmp_path / "expected.jsonl")
    assert counts == {"events": len(events)} and len(expected) == len(events) > 100
    assert [e["uetr"] for e in events] == [x["uetr"] for x in expected]
    keys = [(e["event_ms"], e["uetr"]) for e in events]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    for e in events[:200] + events[-60:]:
        assert xsd_validate(e["xml"].encode()) == []
        assert e["uetr"] in e["xml"] and e["key"] in e["xml"]
    want = reference_features(pl.DataFrame([e["inputs"] for e in events]))
    assert [x["features"] for x in expected] == [list(r[1:]) for r in want.rows()]


def test_export_is_deterministic(dev_run: Path, tmp_path: Path) -> None:
    for out in ("a", "b"):
        export_fixture(dev_run, tmp_path / out, accounts=3, seed=2, edges=True, gzip_files=True)
    for name in ("events.jsonl.gz", "expected.jsonl.gz"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_slice_takes_consecutive_payments_from_a_day(dev_run: Path, tmp_path: Path) -> None:
    export_fixture(dev_run, tmp_path, slice_from_day=15, count=1_000)
    events = lines(tmp_path / "events.jsonl")
    start = json.loads((dev_run / "manifest.json").read_text())["start"]
    start_ms = int(pl.Series([start]).str.to_datetime(time_unit="ms").dt.epoch("ms")[0])
    assert len(events) == 1_000 and events[0]["event_ms"] >= start_ms + 14 * DAY


def test_edge_stream_covers_the_edges() -> None:
    rows = edge_stream(after_ms=1_800_000_000_000)
    for row in rows:
        PaymentEvent.model_validate({k: row[k] for k in PaymentEvent.model_fields})
    times = sorted({r["event_ms"] for r in rows})
    gaps = {b - a for a in times for b in times if b > a}
    assert {3_600_000, DAY, 90 * DAY} <= gaps
    assert any(r["debtor_account"] == r["creditor_account"] for r in rows)
    assert any(r["remittance_text"] and not r["remittance_text"].isascii() for r in rows)
    assert len(times) < len(rows)  # some payments share a millisecond


def test_committed_parity_small_fixture_is_current(dev_run: Path, tmp_path: Path) -> None:
    """make fixture's export from the dev world: events byte for byte, features to rounding.

    The committed features come from macOS, whose log1p agrees with Java's to the bit. Linux's
    glibc log1p can differ in the last bit, so there the features only match to 1e-12.
    """
    export_fixture(dev_run, tmp_path, accounts=40, seed=7, edges=True)
    events = gzip.decompress((SMALL / "events.jsonl.gz").read_bytes())
    assert events == (tmp_path / "events.jsonl").read_bytes()
    committed = lines(SMALL / "expected.jsonl.gz")
    fresh = lines(tmp_path / "expected.jsonl")
    assert [r["uetr"] for r in committed] == [r["uetr"] for r in fresh]
    for old, new in zip(committed, fresh, strict=True):
        assert old["features"] == pytest.approx(new["features"], rel=1e-12, abs=0), old["uetr"]
