"""The rule baseline the credit models must beat (ADR-016 D3), fixed before any data was read."""

import numpy as np
import numpy.typing as npt
import polars as pl


def policy_held(frame: pl.DataFrame) -> npt.NDArray[np.bool_]:
    """Refer a loan with a credit score below 660, an LTV above 95 or a DTI above 45. A missing
    value (-1) never triggers the rule."""
    refer = (
        pl.col("credit_score").is_between(0, 660, closed="left")
        | (pl.col("ltv") > 95)
        | (pl.col("dti") > 45)
    )
    return frame.select(refer.alias("refer"))["refer"].to_numpy().astype(np.bool_)
