"""One-off setup: ``python -m job_radar.rawstore.setup``.

Creates the bucket and its expiry rule from the ``RADAR_S3_*`` settings.
Running it again changes nothing.
"""

import logging

from job_radar.rawstore.s3 import ensure_raw_bucket, make_s3_client
from job_radar.settings import RawStoreSettings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = RawStoreSettings.from_env()
    ensure_raw_bucket(make_s3_client(settings), settings.bucket, settings.expire_days)
    logging.getLogger(__name__).info("bucket %s is ready", settings.bucket)


if __name__ == "__main__":
    main()
