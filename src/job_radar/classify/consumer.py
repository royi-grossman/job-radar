"""The classifier consumer: turns ``posting.discovered`` into stored facts."""

from __future__ import annotations

import logging
import signal
import threading
import time
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from job_radar.classify.chain import run_chain
from job_radar.classify.models import Facts, Field, Method, NormalisedPosting
from job_radar.classify.normalise import normalise_posting
from job_radar.classify.profile import DEFAULT_PROFILE, fit
from job_radar.classify.rules import RulesStage
from job_radar.classify.store import load_facts, load_stored_posting, save_facts
from job_radar.db.api import SchemaMismatch, make_engine, require_current_schema
from job_radar.events.api import ConsumerRunner, ConsumerSpec, Event, Topic, enqueue
from job_radar.obs import api as obs
from job_radar.settings import EventSettings, core_url_from_env

__all__ = ["CONSUMER_NAME", "RULES_CONSUMER", "SPEC", "handle", "main"]

log = logging.getLogger("job_radar.classify")

# Bumped by hand with every new rules version, so the new version replays the topic from the start.
RULES_CONSUMER: Final[Mapping[str, str]] = MappingProxyType({"rules-1": "classifier-v1"})
CONSUMER_NAME: Final = "classifier-v1"
SUMMARY_EVERY: Final = 100

_STAGES: Final = (RulesStage(),)


def _still_holds(kept: Facts, rules: Facts, posting: NormalisedPosting) -> bool:
    """True when facts a model produced still describe the posting as it reads now.

    Every quote must still sit at its stored offsets, and a role family that came without a
    quote of its own must still be the one the rules find.
    """
    for item in kept.evidence:
        text = posting.title if item.field is Field.TITLE else posting.body_text
        if item.start < 0 or text[item.start : item.end] != item.text or not item.text:
            return False
    quoted = any(item.fact == "role_family" for item in kept.evidence)
    return quoted or kept.role_family == rules.role_family


class _Progress:
    """Counts handled postings so that one summary line is logged per `SUMMARY_EVERY`."""

    __slots__ = ("changed", "count", "missing")

    def __init__(self) -> None:
        self.count = 0
        self.changed = 0
        self.missing = 0

    def add(self, *, changed: bool, missing: bool) -> None:
        self.count += 1
        self.changed += changed
        self.missing += missing
        if self.count % SUMMARY_EVERY == 0:
            log.info(
                "classified %s postings (%s new or changed, %s missing)",
                self.count,
                self.changed,
                self.missing,
            )


_progress = _Progress()


def handle(session: Session, event: Event) -> None:
    """Classify the event's posting and, if its facts are new or changed, announce it.

    The facts and the `posting.classified` event are written in the runner's transaction.
    """
    posting_id = int(event.payload["posting_id"])
    with obs.span("classify", posting_id=posting_id) as span:
        stored = load_stored_posting(session, posting_id)
        if stored is None:
            log.warning("posting %s no longer exists; skipped", posting_id)
            _progress.add(changed=False, missing=True)
            span.set("outcome", "missing")
            return
        started = time.perf_counter()
        facts = run_chain(stored.posting, _STAGES)
        if facts.method is Method.NONE:
            # The rules cannot decide it: facts a model read from this text stay while they hold.
            kept = load_facts(session, posting_id)
            if kept is not None and kept.method is Method.LLM:
                normalised = normalise_posting(stored.posting)
                if _still_holds(kept, facts, normalised):
                    facts = kept
        # Only labels the trace span; each user's verdict is computed on read.
        verdict = fit(facts, DEFAULT_PROFILE)
        seconds = time.perf_counter() - started
        span.set("outcome", verdict.value)
        changed = save_facts(session, posting_id, facts)
        if changed:
            enqueue(
                session,
                Topic.POSTING_CLASSIFIED,
                str(posting_id),
                {"posting_id": posting_id, "company_id": stored.company_id},
                replay=event.replay,
            )
        # Counted last, so an attempt that failed above and runs again is not counted twice.
        obs.classified(seconds, verdict.value)
    log.debug("posting %s: %s", posting_id, "changed" if changed else "unchanged")
    _progress.add(changed=changed, missing=False)


SPEC: Final = ConsumerSpec(CONSUMER_NAME, (Topic.POSTING_DISCOVERED,), handle)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    engine = make_engine(core_url_from_env())
    try:
        require_current_schema(engine)
    except (SchemaMismatch, OperationalError) as exc:
        log.error(
            "%s",
            exc if isinstance(exc, SchemaMismatch) else f"cannot reach the database: {exc.orig}",
        )
        engine.dispose()
        return 1
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    obs.setup("classifier")
    try:
        runner = ConsumerRunner(SPEC, engine, EventSettings.from_env())
        try:
            runner.run(stop)
        finally:
            runner.close()
    finally:
        obs.shutdown()
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
