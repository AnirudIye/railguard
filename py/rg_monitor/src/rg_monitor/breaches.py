"""Tier 1 breach rules (§11.2). A None metric never breaches. Matured metrics and duplicates are
reported only."""

from dataclasses import dataclass
from typing import Any

from rg_common.inventory import Severity

PSI_HIGH = 0.25  # §11.2: score PSI over 0.25 is HIGH
PSI_WATCH = 0.10  # §11.2: 0.10 to 0.25 is watch only
CSI_MEDIUM = 0.25  # §11.2: any feature CSI over 0.25 is MEDIUM
HOLD_BAND = (0.0025, 0.01)  # §11.2: hold rate outside 0.25% to 1.0% two days running is MEDIUM
EARLY_RECALL_DROP = 0.30  # §11.2: early recall more than 30% below test recall is HIGH
DLQ_MEDIUM = 0.005  # §11.2: DLQ above 0.5% of volume is MEDIUM


@dataclass(frozen=True)
class Breach:
    metric: str
    feature: str | None
    severity: Severity
    value: float
    threshold: str


def _outside(rate: float | None) -> bool:
    return rate is not None and not HOLD_BAND[0] <= rate <= HOLD_BAND[1]


def breaches(
    today: dict[str, Any], yesterday: dict[str, Any] | None, reference: dict[str, Any]
) -> tuple[list[Breach], list[str]]:
    out: list[Breach] = []
    notes: list[str] = []

    psi = today.get("score_psi")
    if psi is not None and psi > PSI_HIGH:
        out.append(Breach("score_psi", None, Severity.HIGH, psi, f"> {PSI_HIGH}"))
    elif psi is not None and psi >= PSI_WATCH:
        notes.append(f"score PSI {psi:.2f} in watch band")

    for name, v in today.get("csi", {}).items():
        if v is not None and v > CSI_MEDIUM:
            out.append(Breach("csi", name, Severity.MEDIUM, v, f"> {CSI_MEDIUM}"))

    hold = today.get("hold_rate")
    if hold is not None and _outside(hold) and yesterday and _outside(yesterday.get("hold_rate")):
        out.append(
            Breach("hold_rate", None, Severity.MEDIUM, hold, f"outside {HOLD_BAND} 2 days in a row")
        )

    recall = today.get("early_recall")
    test_recall = reference.get("test_recall_at_t_hold")
    if recall is not None:
        if not test_recall:
            notes.append("early recall not compared: no test recall in the reference")
        elif (drop := (test_recall - recall) / test_recall) > EARLY_RECALL_DROP:
            out.append(
                Breach("early_recall", None, Severity.HIGH, drop, f"drop > {EARLY_RECALL_DROP}")
            )

    dlq = today.get("dlq_rate")
    if dlq is not None and dlq > DLQ_MEDIUM:
        out.append(Breach("dlq_rate", None, Severity.MEDIUM, dlq, f"> {DLQ_MEDIUM}"))

    return out, notes
