"""Offline features (spec 8.2, M3 plan D1): the 25 features for a whole run, computed column-wise
with numpy and polars. Same contract and same values as rg_features.reference, which the parity
tests hold it to.

Each payment is an outgoing event of its debtor, an incoming event of its creditor and an event
of its (debtor, creditor) pair. Within an account (or pair) events are in payment order, so a
window [t - W, t) runs from the first event at or after t - W to the payment's own position.
searchsorted finds both ends; counts are the gap and sums come from cumulative sums. A distinct
count is the window count less the earlier events whose previous payment on the same pair is
also inside the window.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_common.features import load_feature_spec
from rg_features.reference import DAY_MS, INPUT_COLUMNS, SECS_30D, SECS_90D

Ints = npt.NDArray[np.int64]
Floats = npt.NDArray[np.float64]
BITS = 26  # group keys pack (group, value) with values below 2**26: at most 67M payments
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S%.3fZ"


@dataclass(frozen=True)
class _Events:
    """One event per payment, sorted by (group, payment order); values are ranks of event time."""

    order: Ints  # payment index of each sorted event
    pos: Ints  # sorted position of each payment's event
    group: Ints  # group of each sorted event
    seq_key: Ints  # (group, payment index) packed, ascending
    rank_key: Ints  # (group, time rank) packed, ascending

    @classmethod
    def of(cls, group: Ints, rank: Ints) -> "_Events":
        order = np.argsort(group, kind="stable")  # payment order already ascends
        pos = np.empty_like(order)
        pos[order] = np.arange(order.size)
        g = group[order]
        return cls(order, pos, g, (g << BITS) | order, (g << BITS) | rank[order])

    def before(self, group: Ints, seq: Ints) -> Ints:
        """Position of the group's first event at or after payment seq."""
        return np.searchsorted(self.seq_key, (group << BITS) | seq).astype(np.int64)

    def since(self, group: Ints, rank: Ints) -> Ints:
        """Position of the group's first event with time rank at least rank."""
        return np.searchsorted(self.rank_key, (group << BITS) | rank).astype(np.int64)

    def previous(self, group: Ints, hi: Ints) -> Ints:
        """Payment index of the group's last event before position hi, or -1."""
        prev = np.maximum(hi - 1, 0)
        same = (hi > 0) & (self.group[prev] == group)
        return np.where(same, self.order[prev], -1)

    def cumsum(self, values: Ints) -> Ints:
        return np.concatenate([[0], np.cumsum(values[self.order])]).astype(np.int64)


def _check_order(frame: pl.DataFrame) -> None:
    t, u = pl.col("event_ms"), pl.col("uetr")
    later = (t > t.shift()) | ((t == t.shift()) & (u > u.shift()))
    if not frame.select(later.slice(1).all()).item():
        raise ValueError("payments must be in strictly increasing (event_time_ms, uetr) order")


def _since_last(t: Ints, last: Ints, cap: float) -> Floats:
    gap = np.minimum((t - t[np.maximum(last, 0)]) / 1000, cap)
    return np.where(last >= 0, gap, -1.0)


def _distinct(ev: _Events, t: Ints, pair_last: Ints, uniq: Ints, window: int) -> Ints:
    """Per payment, how many earlier events in the group's window repeat a counterparty: those
    whose previous payment on the same pair is at or after the window start. Event k counts for
    the later queries of its group up to the last one with time <= its pair's previous time +
    window, so each adds +1 over a contiguous range of sorted positions."""
    prev = pair_last[ev.order]
    k = np.flatnonzero(prev >= 0)
    edge = np.searchsorted(uniq, t[prev[k]] + window, side="right")  # first rank after the edge
    end = ev.since(ev.group[k], edge)  # one past the last query in range
    start = k + 1
    keep = end > start
    m = ev.order.size
    diff = np.bincount(start[keep], minlength=m + 1) - np.bincount(end[keep], minlength=m + 1)
    return np.cumsum(diff)[:m][ev.pos].astype(np.int64)


def offline_features(payments: pl.DataFrame) -> pl.DataFrame:
    """uetr plus the 25 features (float64, spec order) for payments sorted by (event_ms, uetr)."""
    spec = load_feature_spec()
    p = payments.select(
        pl.col("uetr").cast(pl.String),
        pl.col("event_ms").cast(pl.Int64),
        pl.col("amount_cents").cast(pl.Int64),
        *(pl.col(c).cast(pl.String) for c in INPUT_COLUMNS[3:]),
    )
    _check_order(p)
    n = p.height
    if n >= 1 << BITS:
        raise ValueError(f"offline_features handles under {1 << BITS} payments at once")
    t = p["event_ms"].to_numpy().astype(np.int64)
    cents = p["amount_cents"].to_numpy().astype(np.int64)
    seq = np.arange(n, dtype=np.int64)
    codes = pl.concat([p["debtor_account"], p["creditor_account"]]).rank("dense").to_numpy()
    codes = codes.astype(np.int64) - 1
    deb, cred = codes[:n], codes[n:]
    uniq = np.unique(t)
    rank = np.searchsorted(uniq, t).astype(np.int64)

    def edge(window: int) -> Ints:  # time rank of the window's first included instant
        return np.searchsorted(uniq, t - window).astype(np.int64)

    h1, h24, d90 = (spec.windows_ms[w] for w in ("1h", "24h", "90d"))
    r1, r24, r90 = edge(h1), edge(h24), edge(d90)

    out, inn = _Events.of(deb, rank), _Events.of(cred, rank)
    pair = np.unique(deb * (int(codes.max(initial=0)) + 1) + cred, return_inverse=True)[1]
    pairs = _Events.of(pair.astype(np.int64), rank)

    # the debtor's outgoing events before this payment
    hi_o = out.pos
    lo_o1, lo_o24 = out.since(deb, r1), out.since(deb, r24)
    cs_out = out.cumsum(cents)
    out_24h = hi_o - lo_o24
    sent_24h = cs_out[hi_o] - cs_out[lo_o24]
    # the debtor's incoming events before this payment
    hi_di = inn.before(deb, seq)
    cs_in = inn.cumsum(cents)
    in_1h = cs_in[hi_di] - cs_in[inn.since(deb, r1)]
    in_24h = cs_in[hi_di] - cs_in[inn.since(deb, r24)]
    # the creditor's incoming and outgoing events, and the pair's
    hi_ci = inn.pos
    hi_co = out.before(cred, seq)
    hi_p = pairs.pos
    pair_90d = hi_p - pairs.since(pair, r90)
    pair_last = pairs.previous(pair, hi_p)
    new_payee = (pair_90d == 0).astype(np.int64)
    # A new-payee payment means no payment to that creditor in 90 days, so the new-payee events
    # in a 24-hour window all have different creditors and their count is the distinct count.
    cs_new = out.cumsum(new_payee)

    first = np.full(int(codes.max(initial=0)) + 1, np.iinfo(np.int64).max, dtype=np.int64)
    np.minimum.at(first, deb, t)
    np.minimum.at(first, cred, t)

    median = (
        pl.DataFrame({"g": out.group, "a": cents[out.order]})
        .select(pl.col("a").rolling_median(50, min_samples=3).shift(1).over("g"))
        .to_series()
        .to_numpy()[out.pos]
    )
    hour = p.select(
        pl.from_epoch("event_ms", time_unit="ms")
        .dt.replace_time_zone("UTC")
        .dt.convert_time_zone(spec.timezone)
        .dt.hour()
    ).to_series()
    keywords = "|".join(sorted(spec.remit_keywords))
    remit = p.select(
        pl.col("remittance_text")
        .fill_null("")
        .str.to_uppercase()
        .str.contains(f"(?:^|[^A-Z0-9])(?:{keywords})(?:[^A-Z0-9]|$)")
    ).to_series()

    columns: dict[str, npt.ArrayLike] = {
        "amount_log": np.log1p(cents / 100),
        "is_round_amount": cents % 10_000 == 0,
        "hour_local": hour.to_numpy(),
        "is_night": (hour <= 5).to_numpy(),
        "cross_institution": (p["debtor_agent"] != p["creditor_agent"]).to_numpy(),
        "remit_keyword": remit.to_numpy(),
        "dbt_out_count_1h": hi_o - lo_o1,
        "dbt_out_count_24h": out_24h,
        "dbt_out_sum_log_24h": np.log1p(sent_24h / 100),
        "dbt_amount_ratio_median": np.where(np.isnan(median), -1.0, cents / median),
        "dbt_new_payee": new_payee,
        "dbt_new_payees_24h": cs_new[hi_o] - cs_new[lo_o24],
        "dbt_distinct_payees_24h": out_24h - _distinct(out, t, pair_last, uniq, h24),
        "dbt_secs_since_last_out": _since_last(t, out.previous(deb, hi_o), SECS_30D),
        "dbt_age_days": np.minimum((t - first[deb]) / DAY_MS, 365.0),
        "dbt_in_sum_log_1h": np.log1p(in_1h / 100),
        "dbt_secs_since_last_in": _since_last(t, inn.previous(deb, hi_di), SECS_30D),
        "dbt_in_out_ratio_24h": np.minimum(in_24h / (sent_24h + cents), 10.0),
        "cdt_in_count_1h": hi_ci - inn.since(cred, r1),
        "cdt_in_count_24h": hi_ci - inn.since(cred, r24),
        "cdt_distinct_senders_24h": (
            hi_ci - inn.since(cred, r24) - _distinct(inn, t, pair_last, uniq, h24)
        ),
        "cdt_age_days": np.minimum((t - first[cred]) / DAY_MS, 365.0),
        "cdt_out_count_1h": hi_co - out.since(cred, r1),
        "pair_count_90d": pair_90d,
        "pair_secs_since_last": _since_last(t, pair_last, SECS_90D),
    }
    if list(columns) != spec.names:
        raise AssertionError("offline features are out of step with features.v1.yaml")
    return pl.DataFrame(
        {"uetr": p["uetr"]}
        | {name: np.asarray(columns[name], dtype=np.float64) for name in spec.names}
    )


def read_inputs(run_dir: Path, until_ms: int) -> pl.DataFrame:
    """The feature inputs of every payment in the run created at or before until_ms, sorted by
    (event_ms, uetr). Reads only INPUT_COLUMNS, never the ground-truth columns."""
    return (
        pl.scan_parquet(run_dir / "payments.parquet")
        .select(
            "uetr",
            pl.col("created_at")
            .str.to_datetime(TIME_FORMAT, time_unit="ms", time_zone="UTC")
            .dt.epoch("ms")
            .alias("event_ms"),
            *INPUT_COLUMNS[2:],
        )
        .filter(pl.col("event_ms") <= until_ms)
        .sort("event_ms", "uetr")
        .collect()
    )


def run_features(run_dir: Path, until_ms: int) -> pl.DataFrame:
    """uetr, event_ms, amount_cents and the 25 features for every payment up to until_ms."""
    inputs = read_inputs(run_dir, until_ms)
    features = offline_features(inputs)
    return inputs.select("uetr", "event_ms", "amount_cents").hstack(features.drop("uetr"))
