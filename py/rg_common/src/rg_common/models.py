"""Pydantic models for the Kafka value contracts in contracts/schemas (spec 6.2).

Each model mirrors its JSON Schema; the contract tests check both against the same samples.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Uetr = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
]
UtcMillis = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")]
Account = Annotated[str, Field(pattern=r"^CA-9(0[1-9]|1[0-5])-\d{12}$")]
Agent = Annotated[str, Field(pattern=r"^9(0[1-9]|1[0-5])$")]
Max35 = Annotated[str, Field(min_length=1, max_length=35)]
Name = Annotated[str, Field(min_length=1, max_length=140)]
ReasonCode = Literal[
    "AMOUNT_HIGH",
    "AMOUNT_VS_HISTORY",
    "NEW_PAYEE",
    "NEW_PAYEE_HIGH_AMOUNT",
    "MANY_NEW_PAYEES",
    "BURST_OUTGOING",
    "FAST_FORWARDING",
    "PAYEE_FAN_IN",
    "YOUNG_ACCOUNT",
    "YOUNG_PAYEE",
    "NIGHT_TIME",
    "ROUND_AMOUNT",
    "REMITTANCE_KEYWORD",
    "AMOUNT_LOW",
    "QUIET_PAYEE",
    "FAIL_SAFE_REVIEW",
]
ErrorCode = Literal[
    "XSD_INVALID", "PARSE_ERROR", "UNSUPPORTED_CURRENCY", "MISSING_UETR", "BAD_UETR_FORMAT"
]


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class PaymentEvent(_Contract):
    uetr: Uetr
    msg_id: Max35
    end_to_end_id: Max35
    instr_id: Max35
    tx_id: Max35
    created_at: UtcMillis
    amount_cents: int = Field(ge=1)
    currency: Literal["CAD"]
    debtor_account: Account
    debtor_agent: Agent
    debtor_name: Name
    creditor_account: Account
    creditor_agent: Agent
    creditor_name: Name
    remittance_text: str | None = Field(max_length=140)


class Decision(_Contract):
    uetr: Uetr
    event_time: UtcMillis
    decision: Literal["ALLOW", "HOLD", "BLOCK"]
    score: float | None = Field(ge=0, le=1)
    model_name: str | None = Field(min_length=1)
    model_version: int | None = Field(ge=1)
    rules_fired: list[Annotated[str, Field(pattern=r"^R\d{3}$")]]
    reasons: list[ReasonCode] = Field(max_length=6)
    features: list[float]
    feature_spec_version: str | None = Field(pattern=r"^v\d+$")
    debtor_account: Account
    creditor_account: Account
    amount_cents: int = Field(ge=1)
    decided_at_wall: int = Field(ge=0)
    mode: Literal["MODEL", "RULES_ONLY"]

    @model_validator(mode="after")
    def _model_fields_match_mode(self) -> Self:
        if self.mode == "MODEL":
            if None in (self.score, self.model_name, self.model_version, self.feature_spec_version):
                raise ValueError("MODEL decisions need score, model_name, model_version, spec")
            if len(self.features) != 25:
                raise ValueError("MODEL decisions carry exactly 25 features")
        elif self.score is not None or self.model_version is not None:
            raise ValueError("RULES_ONLY decisions have no score or model_version")
        if len(set(self.rules_fired)) != len(self.rules_fired) or len(set(self.reasons)) != len(
            self.reasons
        ):
            raise ValueError("rules_fired and reasons must not repeat")
        return self


class DlqRecord(_Contract):
    received_at_wall: int = Field(ge=0)
    error_code: ErrorCode
    error_detail: str = Field(max_length=500)
    raw: str = Field(max_length=65536)
    kafka_partition: int = Field(ge=0)
    kafka_offset: int = Field(ge=0)


class Label(_Contract):
    uetr: Uetr
    is_fraud: Literal[True]
    fraud_type: Literal["ATO", "APP_SCAM", "MULE", "STRUCTURING"]
    labelled_at: UtcMillis
    source: Literal["CUSTOMER_REPORT", "INVESTIGATION"]


class ShadowScore(_Contract):
    uetr: Uetr
    event_time: UtcMillis
    model_name: str = Field(min_length=1)
    model_version: int = Field(ge=1)
    score: float = Field(ge=0, le=1)
    would_decide: Literal["ALLOW", "HOLD", "BLOCK"]
    champion_version: int | None = Field(ge=1)
    champion_decision: Literal["ALLOW", "HOLD", "BLOCK"]


class LifecycleEventV1(_Contract):
    event_id: Uetr  # a v4 uuid, the same shape
    model_name: str = Field(min_length=1)
    model_version: int = Field(ge=1)
    action: Literal["PROMOTED_SHADOW", "PROMOTED_CHAMPION", "RETIRED", "SHADOW_ENDED"]
    artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    at_wall: UtcMillis
    actor: str = Field(min_length=1)
