"""The hash-checked object store client and the Postgres/S3 fixtures (M5 plan, Task 1)."""

import hashlib
from typing import Any

import pytest
from sqlalchemy import create_engine, text

from rg_common.objectstore import IntegrityError, get_verified, parse_s3_uri, put_bytes, s3_uri


def test_put_then_get_verified_round_trips(s3: Any) -> None:
    sha = put_bytes(s3, "railguard", "models/m/1/model.onnx", b"onnx")
    assert sha == hashlib.sha256(b"onnx").hexdigest()
    assert get_verified(s3, "railguard", "models/m/1/model.onnx", sha) == b"onnx"


def test_get_verified_refuses_changed_bytes(s3: Any) -> None:
    sha = put_bytes(s3, "railguard", "k", b"a")
    s3.put_object(Bucket="railguard", Key="k", Body=b"b")
    with pytest.raises(IntegrityError, match="k"):
        get_verified(s3, "railguard", "k", sha)


def test_s3_uri_round_trips() -> None:
    assert parse_s3_uri(s3_uri("railguard", "models/m/1/x")) == ("railguard", "models/m/1/x")


@pytest.mark.parametrize("uri", ["", "s3://", "s3://b", "s3://b/", "s3:///k", "/b/k", "http://b/k"])
def test_parse_s3_uri_refuses_anything_else(uri: str) -> None:
    with pytest.raises(ValueError, match="not an s3://bucket/key URI"):
        parse_s3_uri(uri)


def test_db_url_fixture_gives_a_fresh_database(db_url: str) -> None:
    with create_engine(db_url).connect() as c:
        assert c.execute(text("select 1")).scalar() == 1
