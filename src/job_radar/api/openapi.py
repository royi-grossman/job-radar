"""Print the API's OpenAPI schema: ``python -m job_radar.api.openapi`` (``make openapi``)."""

import json
import sys

from job_radar.api.app import create_app
from job_radar.settings import ApiSettings

# Building the schema never opens a connection, so these URLs are never used.
_UNUSED_URL = "postgresql+psycopg://unused:unused@127.0.0.1:1/unused"


def schema_text() -> str:
    app = create_app(ApiSettings(db_url=_UNUSED_URL))
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> None:
    sys.stdout.buffer.write(schema_text().encode("utf-8"))


if __name__ == "__main__":
    main()
