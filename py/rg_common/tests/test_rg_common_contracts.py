"""Golden JSON samples against the JSON Schemas and the pydantic models (spec 6.2, 13.1)."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pydantic
import pytest

from rg_common.contracts import CONTRACTS_DIR, load_schema
from rg_common.models import Decision, DlqRecord, Label, PaymentEvent, ShadowScore

MODELS: dict[str, type[pydantic.BaseModel]] = {
    "payment_event": PaymentEvent,
    "decision": Decision,
    "dlq_record": DlqRecord,
    "label": Label,
    "shadow_score": ShadowScore,
}


def _samples(kind: str) -> list[tuple[str, Path]]:
    found = [
        (name, path)
        for name in MODELS
        for path in sorted((CONTRACTS_DIR / "samples" / "json" / name).glob(f"{kind}-*.json"))
    ]
    assert found, f"no {kind} samples found"
    return found


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text())
    return data


@pytest.mark.parametrize(("name", "path"), _samples("valid"), ids=lambda v: str(v))
def test_valid_json_samples_pass_schema_and_round_trip(name: str, path: Path) -> None:
    sample = _load(path)
    jsonschema.Draft202012Validator(load_schema(name)).validate(sample)
    assert MODELS[name].model_validate(sample).model_dump(mode="json") == sample


@pytest.mark.parametrize(("name", "path"), _samples("invalid"), ids=lambda v: str(v))
def test_invalid_json_samples_fail_schema_and_model(name: str, path: Path) -> None:
    sample = _load(path)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(load_schema(name)).validate(sample)
    with pytest.raises(pydantic.ValidationError):
        MODELS[name].model_validate(sample)


@pytest.mark.parametrize("name", list(MODELS))
def test_schemas_forbid_extra_properties(name: str) -> None:
    schema = load_schema(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False


# Contracts with no pydantic model or Java record yet: schema-only samples (lifecycle_event is
# read by the registry and the scorer's later consumer).
SCHEMA_ONLY = ["lifecycle_event"]


@pytest.mark.parametrize("kind", ["valid", "invalid"])
@pytest.mark.parametrize("name", SCHEMA_ONLY)
def test_schema_only_samples(name: str, kind: str) -> None:
    schema = load_schema(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False
    paths = sorted((CONTRACTS_DIR / "samples" / "json" / name).glob(f"{kind}-*.json"))
    assert paths
    for path in paths:
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(_load(path)))
        assert (not errors) == (kind == "valid"), path.name
