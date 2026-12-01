import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from job_radar.rawstore.api import LocalRawStore, RawStore, S3RawStore, make_s3_client
from job_radar.settings import RawStoreSettings
from tests.conftest import S3_ACCESS_KEY, S3_SECRET_KEY

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


@pytest.fixture(scope="session")
def s3_client(s3_endpoint: str) -> "S3Client":
    """One client for the whole session, as in the real program."""
    settings = RawStoreSettings(
        endpoint=s3_endpoint, access_key=S3_ACCESS_KEY, secret_key=S3_SECRET_KEY, bucket="unused"
    )
    return make_s3_client(settings)


@pytest.fixture
def s3_bucket(s3_client: "S3Client") -> str:
    """A new empty bucket for each test."""
    bucket = f"t-{uuid.uuid4().hex[:16]}"
    s3_client.create_bucket(Bucket=bucket)
    return bucket


@dataclass(slots=True, frozen=True)
class Backend:
    """A store plus a way to read its raw (still compressed) bytes behind its back."""

    store: RawStore
    read_stored: Callable[[str], bytes]


@pytest.fixture(params=["local", pytest.param("s3", marks=pytest.mark.integration)])
def backend(request: pytest.FixtureRequest, tmp_path: Path) -> Backend:
    """The contract tests run against every RawStore implementation."""
    if request.param == "local":
        return Backend(LocalRawStore(tmp_path), lambda key: (tmp_path / key).read_bytes())
    client: S3Client = request.getfixturevalue("s3_client")
    bucket: str = request.getfixturevalue("s3_bucket")
    return Backend(
        S3RawStore(client, bucket),
        lambda key: client.get_object(Bucket=bucket, Key=key)["Body"].read(),
    )


@pytest.fixture
def store(backend: Backend) -> RawStore:
    return backend.store
