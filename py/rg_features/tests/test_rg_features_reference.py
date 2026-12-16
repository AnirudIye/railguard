"""Reference features against the spec and a brute-force oracle (spec 8.1-8.3, plan D5)."""

import sys
import time
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from rg_common.features import load_feature_spec
from rg_features.reference import reference_features

sys.path.insert(0, str(Path(__file__).parent))  # the oracle sits next to this test
from oracle import oracle  # noqa: E402

SPEC_NAMES = [
    "amount_log", "is_round_amount", "hour_local", "is_night", "cross_institution",
    "remit_keyword", "dbt_out_count_1h", "dbt_out_count_24h", "dbt_out_sum_log_24h",
    "dbt_amount_ratio_median", "dbt_new_payee", "dbt_new_payees_24h", "dbt_distinct_payees_24h",
    "dbt_secs_since_last_out", "dbt_age_days", "dbt_in_sum_log_1h", "dbt_secs_since_last_in",
    "dbt_in_out_ratio_24h", "cdt_in_count_1h", "cdt_in_count_24h", "cdt_distinct_senders_24h",
    "cdt_age_days", "cdt_out_count_1h", "pair_count_90d", "pair_secs_since_last",
]  # fmt: skip
T0 = 1_798_934_400_000  # 2027-01-03T00:00:00Z
H1, DAY = 3_600_000, 86_400_000
ACCOUNTS = [f"CA-90{i}-00000000000{i}" for i in range(1, 7)]


def payment(
    n: int,
    t: int,
    debtor: int,
    creditor: int,
    cents: int = 10_000,
    remit: str | None = None,
    uetr: str | None = None,
) -> dict[str, Any]:
    return {
        "uetr": uetr or f"00000000-0000-4000-8000-{n:012d}",
        "event_ms": t,
        "amount_cents": cents,
        "debtor_account": ACCOUNTS[debtor],
        "debtor_agent": ACCOUNTS[debtor][3:6],
        "creditor_account": ACCOUNTS[creditor],
        "creditor_agent": ACCOUNTS[creditor][3:6],
        "remittance_text": remit,
    }


def features(stream: list[dict[str, Any]]) -> list[dict[str, float]]:
    ordered = sorted(stream, key=lambda p: (p["event_ms"], p["uetr"]))
    return reference_features(pl.DataFrame(ordered)).drop("uetr").to_dicts()


def test_spec_has_25_features_in_index_order() -> None:
    spec = load_feature_spec()
    assert spec.names == SPEC_NAMES
    assert [f.index for f in spec.features] == list(range(25))
    assert {f.dtype for f in spec.features} == {"float64"}
    assert {f.expected_direction for f in spec.features} <= {"up", "down", "none"}
    assert all(f.reason_code is None or f.reason_code.isupper() for f in spec.features)
    assert spec.timezone == "America/Toronto"
    assert "SAFE" in spec.remit_keywords


def test_spec_declares_data_001_ranges() -> None:
    """DATA-001 (spec 10.6): every feature declares its null-rate ceiling, and every feature with a
    sentinel declares the sentinel-rate range a dataset must fall in."""
    for f in load_feature_spec().features:
        assert f.null_rate_max == 0.0, f.name
        if f.missing_value is None:
            assert f.sentinel_rate is None, f.name
        else:
            assert f.sentinel_rate is not None, f.name
            low, high = f.sentinel_rate
            assert 0 <= low <= high <= 1, f.name


TIMES = [T0, T0 + 1, T0 + H1 - 1, T0 + H1, T0 + H1 + 1, T0 + DAY - 1, T0 + DAY, T0 + DAY + 1,
         T0 + 3 * DAY, T0 + 90 * DAY - 1, T0 + 90 * DAY, T0 + 90 * DAY + 1,
         T0 + 95 * DAY]  # fmt: skip


@st.composite
def streams(draw: st.DrawFn) -> list[dict[str, Any]]:
    n = draw(st.integers(min_value=1, max_value=60))
    out = []
    for i in range(n):
        debtor = draw(st.integers(0, 5))
        pick = draw(st.integers(0, 4))
        creditor = pick if pick < debtor else pick + 1  # anyone but the debtor
        out.append(
            payment(
                i,
                draw(st.sampled_from(TIMES)),
                debtor,
                creditor,
                draw(st.sampled_from([1, 99, 10_000, 12_345, 500_000, 999_999])),
                draw(st.sampled_from([None, "SAFE ACCOUNT TRANSFER", "dinner", "SAFEWAY 12"])),
                uetr=f"{draw(st.integers(0, 2**32 - 1)):08x}-0000-4000-8000-{i:012d}",
            )
        )
    return out


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(streams())
def test_reference_matches_oracle_on_random_streams(stream: list[dict[str, Any]]) -> None:
    ordered = sorted(stream, key=lambda p: (p["event_ms"], p["uetr"]))
    got = reference_features(pl.DataFrame(ordered)).drop("uetr").rows()
    want = oracle(ordered)
    for got_row, want_row, p in zip(got, want, ordered, strict=True):
        for name, g, w in zip(SPEC_NAMES, got_row, want_row, strict=True):
            assert g == pytest.approx(w, rel=1e-12, abs=1e-12), (name, p)


def test_window_excludes_current_and_respects_uetr_tiebreak() -> None:
    a = payment(1, T0, 0, 1, uetr="10000000-0000-4000-8000-000000000001")
    b = payment(2, T0, 0, 2, uetr="20000000-0000-4000-8000-000000000002")
    rows = features([b, a])
    assert [r["dbt_out_count_1h"] for r in rows] == [0, 1]  # a is earlier: smaller UETR


def test_window_lower_edge_is_inclusive() -> None:
    rows = features(
        [payment(1, T0, 0, 1), payment(2, T0 + H1, 0, 2), payment(3, T0 + H1 + 1, 0, 3)]
    )
    assert rows[1]["dbt_out_count_1h"] == 1  # exactly one hour earlier counts
    assert rows[2]["dbt_out_count_1h"] == 1  # one hour and 1 ms earlier doesn't


def test_first_seen_as_creditor_starts_the_age_clock() -> None:
    rows = features([payment(1, T0, 0, 1), payment(2, T0 + 2 * DAY, 1, 2)])
    assert rows[0]["cdt_age_days"] == 0.0
    assert rows[1]["dbt_age_days"] == 2.0  # account 1 was first seen receiving at T0
    assert rows[1]["cdt_age_days"] == 0.0  # account 2 first appears now


def test_amount_ratio_median_needs_three_and_uses_last_50() -> None:
    stream = [payment(i, T0 + i, 0, 1, cents=100 * (i + 1)) for i in range(60)]
    rows = features(stream)
    assert [r["dbt_amount_ratio_median"] for r in rows[:3]] == [-1, -1, -1]
    assert rows[3]["dbt_amount_ratio_median"] == 400 / 200  # median of 100, 200, 300
    # payment 59 (6,000 cents): last 50 earlier amounts are 1,000..5,900; median 3,450
    assert rows[59]["dbt_amount_ratio_median"] == pytest.approx(6_000 / 3_450)


def test_dst_spring_forward_hours() -> None:
    before = 1_805_007_599_999  # 2027-03-14T06:59:59.999Z = 01:59:59.999 EST
    after = before + 1  # 07:00:00.000Z = 03:00 EDT (02:00 doesn't exist that day)
    rows = features([payment(1, before, 0, 1), payment(2, after, 2, 3)])
    assert [r["hour_local"] for r in rows] == [1, 3]
    assert [r["is_night"] for r in rows] == [1, 1]


def test_caps_and_sentinels() -> None:
    rows = features(
        [payment(1, T0, 0, 1), payment(2, T0 + 40 * DAY, 0, 1), payment(3, T0 + 40 * DAY, 4, 5)]
    )
    assert rows[0]["dbt_secs_since_last_out"] == -1
    assert rows[0]["dbt_secs_since_last_in"] == -1
    assert rows[0]["pair_secs_since_last"] == -1
    assert rows[1]["dbt_secs_since_last_out"] == 2_592_000  # 40 days, capped at 30
    assert rows[1]["pair_secs_since_last"] == 40 * 86_400  # under the 90-day cap
    assert rows[1]["dbt_new_payee"] == 0 and rows[1]["pair_count_90d"] == 1


def test_remit_keyword_whole_tokens_only() -> None:
    rows = features([
        payment(1, T0, 0, 1, remit="SAFE ACCOUNT TRANSFER"),
        payment(2, T0 + 1, 0, 1, remit="SAFEWAY 12"),
        payment(3, T0 + 2, 0, 1, remit="crypto-gains"),
        payment(4, T0 + 3, 0, 1, remit=None),
    ])  # fmt: skip
    assert [r["remit_keyword"] for r in rows] == [1, 0, 1, 0]


def test_reference_rejects_unsorted_input() -> None:
    with pytest.raises(ValueError, match="order"):
        reference_features(pl.DataFrame([payment(2, T0 + 5, 0, 1), payment(1, T0, 0, 1)]))


def test_reference_speed_on_10k_payments() -> None:
    stream = [payment(i, T0 + i * 1_000, i % 6, (i + 1) % 6) for i in range(10_000)]
    started = time.perf_counter()
    features(stream)
    # 1.3 s on the laptop; CI's small runner with coverage on takes up to 19 s.
    assert time.perf_counter() - started < 60


def test_v2_is_v1_with_age_capped_at_14() -> None:
    v1, v2 = load_feature_spec("v1"), load_feature_spec("v2")
    assert v2.version == "v2" and v2.names == v1.names
    assert v2.caps == {"dbt_age_days": 14.0, "cdt_age_days": 14.0}
    assert v1.caps == {} and all(f.cap is None for f in v1.features)

    def same(f: Any) -> tuple[Any, ...]:
        return (f.index, f.dtype, f.entity, f.window, f.missing_value, f.expected_direction,
                f.reason_code, f.null_rate_max, f.sentinel_rate)  # fmt: skip

    assert [same(f) for f in v1.features] == [same(f) for f in v2.features]
    assert (v1.timezone, v1.windows_ms, v1.remit_keywords) == (
        v2.timezone,
        v2.windows_ms,
        v2.remit_keywords,
    )
