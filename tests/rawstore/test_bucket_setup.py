import uuid
from typing import TYPE_CHECKING

import pytest
from botocore.exceptions import ClientError

from job_radar.rawstore.api import ensure_raw_bucket
from job_radar.rawstore.setup import main
from tests.conftest import S3_ACCESS_KEY, S3_SECRET_KEY

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

pytestmark = pytest.mark.integration


def _new_bucket_name() -> str:
    return f"t-{uuid.uuid4().hex[:16]}"


def _rules(client: "S3Client", bucket: str) -> list[dict[str, object]]:
    return [
        dict(rule) for rule in client.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
    ]


def test_ensure_creates_bucket_and_one_30_day_rule_on_raw(s3_client: "S3Client") -> None:
    bucket = _new_bucket_name()
    ensure_raw_bucket(s3_client, bucket, 30)
    (rule,) = _rules(s3_client, bucket)
    assert rule["Status"] == "Enabled"
    assert rule["Filter"] == {"Prefix": "raw/"}
    assert rule["Expiration"] == {"Days": 30}


def test_ensure_twice_is_fine_and_keeps_one_rule(s3_client: "S3Client") -> None:
    bucket = _new_bucket_name()
    ensure_raw_bucket(s3_client, bucket, 30)
    ensure_raw_bucket(s3_client, bucket, 30)
    assert len(_rules(s3_client, bucket)) == 1


def test_ensure_with_new_days_updates_the_rule(s3_client: "S3Client") -> None:
    bucket = _new_bucket_name()
    ensure_raw_bucket(s3_client, bucket, 7)
    ensure_raw_bucket(s3_client, bucket, 14)
    (rule,) = _rules(s3_client, bucket)
    assert rule["Expiration"] == {"Days": 14}


def test_ensure_keeps_an_existing_bucket_and_its_objects(s3_client: "S3Client") -> None:
    bucket = _new_bucket_name()
    s3_client.create_bucket(Bucket=bucket)
    s3_client.put_object(Bucket=bucket, Key="raw/a/2026-12-01/x.json.gz", Body=b"x")
    ensure_raw_bucket(s3_client, bucket, 30)
    assert (
        s3_client.get_object(Bucket=bucket, Key="raw/a/2026-12-01/x.json.gz")["Body"].read() == b"x"
    )


@pytest.mark.parametrize("days", [0, -1])
def test_ensure_rejects_days_below_one(s3_client: "S3Client", days: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        ensure_raw_bucket(s3_client, _new_bucket_name(), days)


def test_ensure_does_not_swallow_other_errors(s3_client: "S3Client") -> None:
    with pytest.raises(ClientError):
        ensure_raw_bucket(s3_client, "X", 30)  # not a valid bucket name


def test_setup_entry_point_reads_settings_and_sets_the_rule(
    s3_client: "S3Client", s3_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bucket = _new_bucket_name()
    monkeypatch.setenv("RADAR_S3_ENDPOINT", s3_endpoint)
    monkeypatch.setenv("RADAR_S3_ACCESS_KEY", S3_ACCESS_KEY)
    monkeypatch.setenv("RADAR_S3_SECRET_KEY", S3_SECRET_KEY)
    monkeypatch.setenv("RADAR_S3_BUCKET", bucket)
    monkeypatch.setenv("RADAR_RAW_EXPIRE_DAYS", "30")
    main()
    main()
    (rule,) = _rules(s3_client, bucket)
    assert rule["Expiration"] == {"Days": 30}
