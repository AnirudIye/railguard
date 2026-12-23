"""S3 client with sha256-checked reads: a changed object is refused, never served."""

import hashlib
from typing import Any

import boto3
from botocore.config import Config

from rg_common.settings import Settings


class IntegrityError(Exception):
    """An object's bytes no longer match the sha256 recorded for it."""


def s3_client(settings: Settings) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


def put_bytes(client: Any, bucket: str, key: str, data: bytes) -> str:
    client.put_object(Bucket=bucket, Key=key, Body=data)
    return hashlib.sha256(data).hexdigest()


def get_verified(client: Any, bucket: str, key: str, sha256: str) -> bytes:
    data: bytes = client.get_object(Bucket=bucket, Key=key)["Body"].read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise IntegrityError(f"s3://{bucket}/{key} does not match sha256 {sha256}")
    return data


def s3_uri(bucket: str, key: str) -> str:
    return f"s3://{bucket}/{key}"


def parse_s3_uri(uri: str) -> tuple[str, str]:
    bucket, _, key = uri.removeprefix("s3://").partition("/")
    if not (uri.startswith("s3://") and bucket and key):
        raise ValueError(f"not an s3://bucket/key URI: {uri!r}")
    return bucket, key
