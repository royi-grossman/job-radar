"""Acceptance tests for part 5 (events): Apache Kafka KRaft + transactional outbox.

Written from the spec only:

* docs/03-architecture.md  --  section 3.11 (parts 5a and 5b), section 4.1,
* docs/adr/0003-kafka-outbox.md

No implementation file was read to write these tests. They define the public
contract that ``job_radar.events`` must implement; until the part 5
implementation lands, tests that import it are skipped.
"""
