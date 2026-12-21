"""Reads Freddie Mac's Single-Family Loan-Level Dataset sample files (ADR-016).

Each sample_YYYY.zip holds an origination file and a monthly performance file, pipe-delimited with
no header. The performance file decides one thing, the 12-month outcome, and nothing else in it
leaves this module. Errors give file names, column names and counts, never a value from a row.
"""

import io
import zipfile
from datetime import date
from pathlib import Path

import polars as pl

ORIGINATION_COLUMNS = (
    "credit_score", "first_payment", "first_time_buyer", "maturity", "msa", "mi_pct", "units",
    "occupancy", "cltv", "dti", "upb", "ltv", "rate", "channel", "prepayment_penalty",
    "amortization", "state", "property_type", "postal_code", "loan_id", "purpose", "term_months",
    "borrowers", "seller", "super_conforming", "pre_harp_loan_id", "special_program", "harp",
    "valuation_method", "interest_only", "vantage_score",
)  # fmt: skip
PERFORMANCE_FILE_COLUMNS = (
    "loan_id", "period", "current_upb", "delinquency", "loan_age", "months_to_maturity",
    "defect_settlement_date", "modification_flag", "zero_balance_code", "zero_balance_date",
    "current_rate", "non_interest_upb", "last_paid_installment", "mi_recoveries",
    "net_sales_proceeds", "non_mi_recoveries", "total_expenses", "legal_costs",
    "maintenance_costs", "taxes_insurance", "misc_expenses", "actual_loss",
    "cumulative_modification_cost", "step_indicator", "payment_deferral_flag", "estimated_ltv",
    "zero_balance_upb", "delinquent_interest", "disaster_delinquency", "assistance_plan",
    "current_modification_cost", "interest_bearing_upb", "mi_cancellation", "servicer",
    "unlisted",  # the data guide's text stops at 34 columns; this one is mostly blank
)  # fmt: skip
PERFORMANCE_COLUMNS = PERFORMANCE_FILE_COLUMNS[1:]  # DATA-005: none may be in the dataset

# The code each number uses for "not available".
NUMBERS = {
    "credit_score": 9999, "mi_pct": 999, "units": 99, "cltv": 999, "dti": 999, "upb": None,
    "ltv": 999, "rate": None, "term_months": None, "borrowers": 99,
}  # fmt: skip
CODES = {
    "first_time_buyer": ("Y", "N"),
    "occupancy": ("P", "I", "S"),
    "channel": ("R", "B", "C", "T"),
    "property_type": ("SF", "CO", "PU", "MH", "CP"),
    "purpose": ("P", "C", "N", "R"),
}
NOT_AVAILABLE = ("", "9", "99")
LOAN_ID = r"^[FA]\d{2}Q[1-4]\d{7}$"
WINDOW_MONTHS = 12
AS_OF = date(2026, 6, 30)  # the last month of activity in the release
PAID_OFF = "01"
DEFAULT_CODES = ("02", "03", "09")  # third-party sale, short sale or charge-off, REO
UNKNOWN_CODES = ("15", "16", "96")  # sold, securitised, or removed for a defect


def _read(z: zipfile.ZipFile, member: str, names: tuple[str, ...], keep: list[str]) -> pl.DataFrame:
    data = z.read(member)
    if not data:
        return pl.DataFrame(schema=dict.fromkeys(keep, pl.String))
    found = data[: data.index(b"\n")].count(b"|") + 1
    if found != len(names):
        raise ValueError(f"{member}: expected {len(names)} columns, found {found}")
    frame = pl.read_csv(
        io.BytesIO(data),
        separator="|",
        has_header=False,
        new_columns=list(names),
        infer_schema=False,
        quote_char=None,
    )
    if data.count(b"|") != frame.height * (len(names) - 1):
        raise ValueError(f"{member}: not every row has {len(names)} columns")
    return frame.select(pl.col(keep).fill_null(""))


def _require(frame: pl.DataFrame, member: str, column: str, valid: pl.Expr) -> None:
    bad = frame.select((~valid).fill_null(True).sum()).item()
    if bad:
        raise ValueError(f"{member}: {bad} rows have an unexpected {column}")


def _month_index(column: str) -> pl.Expr:
    """YYYYMM as a count of months, so a window is plain arithmetic."""
    return (
        pl.col(column).str.slice(0, 4).cast(pl.Int32) * 12
        + pl.col(column).str.slice(4, 2).cast(pl.Int32)
        - 1
    )


def _outcomes(loans: pl.DataFrame, reports: pl.DataFrame) -> pl.DataFrame:
    """loan_id and outcome: 90 or more days delinquent, or lost, in the 12 months from the first
    payment. Calendar months, because loan age restarts when a loan is modified. Unknown: a loan
    that was sold or removed, one with no report in the window (most start after it), one whose
    reports stop with no reason, and one whose window ends after the data does."""
    status, code = pl.col("delinquency"), pl.col("zero_balance_code")
    age = pl.col("month") - pl.col("first")
    inside = age >= 0
    window = (
        loans.select("loan_id", first=_month_index("first_payment"))
        .join(reports.with_columns(month=_month_index("period")), on="loan_id")
        .filter(age < WINDOW_MONTHS)
        .group_by("loan_id")
        .agg(
            bad=(
                inside
                & (
                    (status.cast(pl.Int32, strict=False) >= 3).fill_null(False)
                    | (status == "RA")
                    | code.is_in(DEFAULT_CODES)
                )
            ).any(),
            removed=code.is_in(UNKNOWN_CODES).any(),
            ended=(inside & (code != "")).any(),
            full=(age == WINDOW_MONTHS - 1).any(),
            reported=(inside & (status != "XX")).any(),
            paid_first=(~inside & (code == PAID_OFF)).any(),
        )
    )
    last = AS_OF.year * 12 + AS_OF.month - 1
    beyond = _month_index("first_payment") + WINDOW_MONTHS - 1 > last
    return loans.select("loan_id", beyond=beyond).join(window, on="loan_id", how="left").select(
        "loan_id",
        outcome=pl.when(pl.col("beyond"))
        .then(pl.lit("UNKNOWN"))
        .when(pl.col("bad"))
        .then(pl.lit("DEFAULT"))
        .when(pl.col("paid_first"))
        .then(pl.lit("NO_DEFAULT"))
        .when(
            pl.col("bad").is_null()
            | pl.col("removed")
            | ~pl.col("reported")
            | ~(pl.col("full") | pl.col("ended"))
        )
        .then(pl.lit("UNKNOWN"))
        .otherwise(pl.lit("NO_DEFAULT")),
    )  # fmt: skip


def load_year(path: Path) -> pl.DataFrame:
    """One row per loan in sample_YYYY.zip: typed origination fields with nulls for "not
    available", the origination quarter's first day, and the 12-month outcome."""
    year = int(path.stem[-4:])
    orig, perf = f"sample_orig_{year}.txt", f"sample_perf_{year}.txt"
    with zipfile.ZipFile(path) as z:
        loans = _read(z, orig, ORIGINATION_COLUMNS, ["loan_id", "first_payment", *NUMBERS, *CODES])
        reports = _read(
            z, perf, PERFORMANCE_FILE_COLUMNS,
            ["loan_id", "period", "delinquency", "zero_balance_code"],
        )  # fmt: skip
    # The ID says which year a loan belongs to: a file can hold a few from the next.
    years = {f"{y % 100:02d}": y for y in (year - 1, year, year + 1)}
    in_year = pl.col("loan_id").str.slice(1, 2).is_in(list(years))
    _require(loans, orig, "loan_id", pl.col("loan_id").str.contains(LOAN_ID) & in_year)
    month = r"^\d{4}(0[1-9]|1[0-2])$"
    _require(loans, orig, "first_payment", pl.col("first_payment").str.contains(month))
    for name, known in CODES.items():
        _require(loans, orig, name, pl.col(name).is_in([*known, *NOT_AVAILABLE]))
    for name in NUMBERS:
        number = pl.col(name).cast(pl.Float64, strict=False).is_not_null()
        _require(loans, orig, name, number | (pl.col(name) == ""))
    _require(reports, perf, "period", pl.col("period").str.contains(month))
    _require(reports, perf, "delinquency", pl.col("delinquency").str.contains(r"^(\d+|RA|XX)$"))
    codes = ["", PAID_OFF, *DEFAULT_CODES, *UNKNOWN_CODES]
    _require(reports, perf, "zero_balance_code", pl.col("zero_balance_code").is_in(codes))
    repeated = loans.height - loans["loan_id"].n_unique()
    if repeated:
        raise ValueError(f"{orig}: {repeated} loan IDs appear more than once")

    made = pl.col("loan_id").str.slice(1, 2).replace_strict(years, return_dtype=pl.Int32)
    quarter = pl.col("loan_id").str.slice(4, 1).cast(pl.Int32)
    return loans.join(_outcomes(loans, reports), on="loan_id", maintain_order="left").select(
        "loan_id",
        quarter_start=pl.date(made, quarter * 3 - 2, 1),
        first_payment=(pl.col("first_payment") + "01").str.to_date("%Y%m%d"),
        **{
            name: pl.when(pl.col(name) != str(missing)).then(
                pl.col(name).cast(pl.Float64, strict=False)
            )
            for name, missing in NUMBERS.items()
        },
        **{
            name: pl.when(pl.col(name).is_in(known)).then(pl.col(name))
            for name, known in CODES.items()
        },
        outcome=pl.col("outcome"),
    )
