"""RawStore on any S3-compatible server (SeaweedFS in Compose, or AWS S3)."""

import logging
from collections.abc import Iterator
from datetime import date, datetime
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from job_radar.rawstore.base import (
    KEY_PREFIX,
    check_key,
    compress,
    day_prefix,
    days,
    decompress,
    make_key,
)
from job_radar.settings import RawStoreSettings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import LifecycleRuleTypeDef

log = logging.getLogger(__name__)

_NO_SUCH_KEY = frozenset({"NoSuchKey", "404", "NotFound"})
_NO_BUCKET = frozenset({"NoSuchBucket", "404", "NotFound"})
_NO_LIFECYCLE = frozenset({"NoSuchLifecycleConfiguration", "404", "NotFound"})
_BUCKET_EXISTS = frozenset({"BucketAlreadyOwnedByYou", "BucketAlreadyExists"})
RULE_ID = "expire-raw"
_PATH_STYLE = Config(s3={"addressing_style": "path"})


def make_s3_client(settings: RawStoreSettings) -> "S3Client":
    """Build the boto3 client. Create one per process and share it.

    Path-style addressing (``http://host/bucket/key``) is what SeaweedFS expects;
    AWS keeps its own default.
    """
    config = None if settings.endpoint.endswith(".amazonaws.com") else _PATH_STYLE
    return boto3.client(
        "s3",
        endpoint_url=settings.endpoint,
        aws_access_key_id=settings.access_key,
        aws_secret_access_key=settings.secret_key,
        region_name="us-east-1",
        config=config,
    )


class S3RawStore:
    """Stores gzip-compressed bodies as objects in one bucket."""

    __slots__ = ("_bucket", "_client")

    def __init__(self, client: "S3Client", bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def put(self, source_key: str, name: str, body: bytes, fetched_at: datetime) -> str:
        key = make_key(source_key, name, fetched_at)
        self._client.put_object(
            Bucket=self._bucket, Key=key, Body=compress(body), ContentType="application/gzip"
        )
        log.debug("stored %s", key)
        return key

    def get(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=check_key(key))
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in _NO_SUCH_KEY:
                raise FileNotFoundError(key) from exc
            raise
        return decompress(response["Body"].read())

    def iter_keys(self, source_key: str, start: date, end: date) -> Iterator[str]:
        day_prefix(source_key, start)  # raises ValueError now, not on the first next()
        return self._iter_keys(source_key, start, end)

    def _iter_keys(self, source_key: str, start: date, end: date) -> Iterator[str]:
        paginator = self._client.get_paginator("list_objects_v2")
        for day in days(start, end):
            prefix = day_prefix(source_key, day)
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                yield from (item["Key"] for item in page.get("Contents", ()))


def _error_code(exc: ClientError) -> str | None:
    return exc.response.get("Error", {}).get("Code")


def _expire_rule(expire_days: int) -> "LifecycleRuleTypeDef":
    # Filter.Prefix, not the deprecated top-level Prefix.
    return {
        "ID": RULE_ID,
        "Status": "Enabled",
        "Filter": {"Prefix": KEY_PREFIX},
        "Expiration": {"Days": expire_days},
    }


def ensure_raw_bucket(client: "S3Client", bucket: str, expire_days: int) -> None:
    """Create the bucket if missing and keep one rule: expire ``raw/`` after ``expire_days``.

    Safe to run any number of times. The server enforces the rule (on SeaweedFS the
    lifecycle worker does, see compose.yaml); the program never deletes raw objects.
    """
    if expire_days < 1:
        raise ValueError("expire_days must be at least 1")
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as exc:
        if _error_code(exc) not in _NO_BUCKET:
            raise
        try:
            client.create_bucket(Bucket=bucket)
            log.info("created bucket %s", bucket)
        except ClientError as create_exc:
            if _error_code(create_exc) not in _BUCKET_EXISTS:
                raise
    rule = _expire_rule(expire_days)
    try:
        current = client.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
    except ClientError as exc:
        if _error_code(exc) not in _NO_LIFECYCLE:
            raise
        current = []
    if current == [rule]:
        return
    client.put_bucket_lifecycle_configuration(
        Bucket=bucket, LifecycleConfiguration={"Rules": [rule]}
    )
    log.info("set lifecycle on %s: expire %s after %s days", bucket, KEY_PREFIX, expire_days)
