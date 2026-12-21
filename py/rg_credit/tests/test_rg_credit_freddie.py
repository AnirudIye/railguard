"""The Freddie Mac loader and the 12-month default flag, on generated loans."""

import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from rg_credit.freddie import load_year

WriteYear = Callable[[Path, int, list[dict[str, Any]]], Path]


@pytest.mark.parametrize(
    ("statuses", "zero", "expected"),
    [
        (["00"] * 12, None, "NO_DEFAULT"),
        (["00"] * 9 + ["01", "02", "03"], None, "DEFAULT"),  # 90 days in report 12
        (["00"] * 10 + ["01", "02", "03"], None, "NO_DEFAULT"),  # report 13 is outside
        (["00"] * 5 + ["RA"], "09", "DEFAULT"),
        (["00"] * 4, "01", "NO_DEFAULT"),  # paid off early
        (["00"] * 4, "02", "DEFAULT"),
        (["00"] * 4, "96", "UNKNOWN"),
        (["00"] * 4, "16", "UNKNOWN"),
        (["00"] * 4, None, "UNKNOWN"),  # reports stop
        ([], None, "UNKNOWN"),  # no report at all
        (["XX"] * 12, None, "UNKNOWN"),
        (["XX"] * 11 + ["00"], None, "NO_DEFAULT"),
        (["00", "01", "02", "03"], "96", "DEFAULT"),  # default came first
        (["00"] * 14, "96", "NO_DEFAULT"),  # removed after the window
    ],
)
def test_outcome(
    write_year: WriteYear, tmp_path: Path, statuses: list[str], zero: str | None, expected: str
) -> None:
    path = write_year(tmp_path, 2005, [{"statuses": statuses, "zero": zero}, {}])
    assert load_year(path)["outcome"].to_list() == [expected, "NO_DEFAULT"]


@pytest.mark.parametrize(
    ("loan", "expected"),
    [
        ({"start": -2, "statuses": ["00"] * 2, "zero": "01"}, "NO_DEFAULT"),  # paid off first
        ({"start": -2, "statuses": ["00"] * 2, "zero": "96"}, "UNKNOWN"),  # removed first
        ({"start": -2, "statuses": ["00"] * 2}, "UNKNOWN"),
        ({"start": 12, "statuses": ["00"] * 6}, "UNKNOWN"),  # reports start after the window
        ({"start": 5, "statuses": ["00"] * 7}, "NO_DEFAULT"),  # seen at the window's end
    ],
)
def test_outcome_when_reports_do_not_start_at_the_first_payment(
    write_year: WriteYear, tmp_path: Path, loan: dict[str, Any], expected: str
) -> None:
    assert load_year(write_year(tmp_path, 2005, [loan]))["outcome"].to_list() == [expected]


def test_a_window_past_the_last_month_of_data_is_unknown(
    write_year: WriteYear, tmp_path: Path
) -> None:
    # Known only because it went bad early, so counting it would overstate the default rate.
    bad = {"statuses": ["03"] * 3}
    loans = [bad | {"first_payment": "202507"}, bad | {"first_payment": "202508"}]
    assert load_year(write_year(tmp_path, 2025, loans))["outcome"].to_list() == [
        "DEFAULT", "UNKNOWN",
    ]  # fmt: skip


def test_missing_codes_are_null(write_year: WriteYear, tmp_path: Path) -> None:
    codes = {
        "credit_score": "9999", "ltv": "999", "cltv": "999", "dti": "999", "mi_pct": "999",
        "units": "99", "borrowers": "99", "occupancy": "9", "first_time_buyer": "9",
        "channel": "9", "property_type": "99", "purpose": "9",
    }  # fmt: skip
    row = load_year(write_year(tmp_path, 2005, [codes])).row(0, named=True)
    assert {name: row[name] for name in codes} == dict.fromkeys(codes)


def test_values_are_typed(write_year: WriteYear, tmp_path: Path) -> None:
    row = load_year(write_year(tmp_path, 2005, [{}])).row(0, named=True)
    assert (row["credit_score"], row["rate"], row["upb"]) == (740, 6.5, 200_000)
    assert row["first_payment"] == date(2005, 3, 1)


@pytest.mark.parametrize(
    ("year", "loan_id", "start"),
    [
        (1999, "F99Q30000001", date(1999, 7, 1)),
        (2024, "A24Q40000001", date(2024, 10, 1)),
        (2008, "F09Q10000001", date(2009, 1, 1)),
        (2000, "F99Q40000001", date(1999, 10, 1)),
    ],
)
def test_quarter_comes_from_the_loan_id(
    write_year: WriteYear, tmp_path: Path, year: int, loan_id: str, start: date
) -> None:
    assert (
        load_year(write_year(tmp_path, year, [{"loan_id": loan_id}]))["quarter_start"][0] == start
    )


def test_a_modified_loans_reset_age_does_not_move_the_window(
    write_year: WriteYear, tmp_path: Path
) -> None:
    late = {"statuses": ["00"] * 12 + ["03"] * 3, "ages": [*range(12), 0, 1, 2]}
    assert load_year(write_year(tmp_path, 2005, [late]))["outcome"][0] == "NO_DEFAULT"


def test_wrong_column_count_raises(tmp_path: Path) -> None:
    path = tmp_path / "sample_2005.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sample_orig_2005.txt", "|".join(["1"] * 30) + "\n")
        z.writestr("sample_perf_2005.txt", "")
    with pytest.raises(ValueError, match=r"sample_orig_2005.txt.*31 columns.*30"):
        load_year(path)


def test_one_short_row_raises(write_year: WriteYear, tmp_path: Path) -> None:
    good = write_year(tmp_path / "good", 2005, [{}, {}])
    with zipfile.ZipFile(good) as z:
        orig, perf = (z.read(f"sample_{k}_2005.txt").decode() for k in ("orig", "perf"))
    path = tmp_path / "sample_2005.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sample_orig_2005.txt", orig[: orig.rindex("|")] + "\n")
        z.writestr("sample_perf_2005.txt", perf)
    with pytest.raises(ValueError, match="sample_orig_2005.txt"):
        load_year(path)


@pytest.mark.parametrize(
    ("loans", "words"),
    [
        ([{"loan_id": "F05Q10000007"}] * 2, "1 loan IDs"),
        ([{"credit_score": "7x4"}], "credit_score"),
        ([{"purpose": "Q"}], "purpose"),
        ([{"loan_id": "F09Q10000007"}], "loan_id"),  # not near this file's year
        ([{"statuses": ["0?"] * 12}], "delinquency"),
    ],
)
def test_bad_data_raises_without_showing_a_row(
    write_year: WriteYear, tmp_path: Path, loans: list[dict[str, Any]], words: str
) -> None:
    with pytest.raises(ValueError, match=words) as error:
        load_year(write_year(tmp_path, 2005, loans))
    assert not any(v in str(error.value) for v in ("0000007", "7x4", "0?"))
