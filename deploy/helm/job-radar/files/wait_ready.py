"""Init step of the application pods: wait until what they need exists.

    python wait_ready.py schema [topics]

``schema`` waits until the database is at the revision this image was built with (the
migration Job sets it). ``topics`` waits until the Kafka topics exist (the setup Job creates
them). Exits 1 after the deadline, so the pod restarts the step and shows why.
"""

import os
import sys
import time

from confluent_kafka.admin import AdminClient
from sqlalchemy.exc import OperationalError

from job_radar.db.api import SchemaMismatch, make_engine, require_current_schema
from job_radar.events.topics import TOPIC_SPECS, dlq_topic, kafka_topic, retry_topic
from job_radar.settings import EventSettings

DEADLINE_SECONDS = 900
PAUSE_SECONDS = 3


def database_is_current() -> bool:
    url = os.environ.get("RADAR_DB_CORE_URL") or os.environ["RADAR_DB_API_URL"]
    engine = make_engine(url)
    try:
        require_current_schema(engine, wait_seconds=0, retry_seconds=1)
    except (SchemaMismatch, OperationalError) as exc:
        print(f"database not ready: {type(exc).__name__}", flush=True)
        return False
    finally:
        engine.dispose()
    return True


def topics_exist() -> bool:
    settings = EventSettings.from_env()
    wanted = set()
    for topic, spec in TOPIC_SPECS.items():
        wanted.update((kafka_topic(topic, settings), dlq_topic(topic, settings)))
        if spec.one_event_per_key:
            wanted.add(retry_topic(topic, settings))
    try:
        known = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers}).list_topics(
            timeout=5
        )
    except Exception as exc:
        print(f"kafka not ready: {type(exc).__name__}", flush=True)
        return False
    missing = sorted(wanted - set(known.topics))
    if missing:
        print(f"topics missing: {', '.join(missing)}", flush=True)
    return not missing


CHECKS = {"schema": database_is_current, "topics": topics_exist}


def main(names: list[str]) -> int:
    unknown = [name for name in names if name not in CHECKS]
    if unknown or not names:
        print(f"usage: wait_ready.py {'|'.join(CHECKS)} ...", file=sys.stderr)
        return 2
    deadline = time.monotonic() + DEADLINE_SECONDS
    for name in names:
        while not CHECKS[name]():
            if time.monotonic() > deadline:
                print(f"gave up waiting for {name}", flush=True)
                return 1
            time.sleep(PAUSE_SECONDS)
        print(f"{name} is ready", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
