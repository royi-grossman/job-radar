"""The ``job-radar`` command line: sync companies, check boards, poll, review boards."""

import argparse
import logging
import os
import re
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from job_radar.classify.llm.api import (
    ChatClient,
    LlmCounts,
    LlmUnavailable,
    export_prompts,
    import_answers,
    run_llm,
)
from job_radar.companies.api import (
    DEFAULT_TECHMAP_PATH,
    DEFAULT_TECHMAP_URL,
    SyncAlreadyRunning,
    TechmapRepo,
    TechmapSyncError,
    rebuild_companies,
    set_board_status,
    sync_techmap,
)
from job_radar.db.api import (
    Ats,
    AtsBoard,
    BoardStatus,
    Company,
    SchemaMismatch,
    make_engine,
)
from job_radar.embed.api import (
    MODEL_FILES,
    CvError,
    DownloadError,
    ModelNotFound,
    cv_text,
    download_model,
    load_embedder,
    run_embed,
)
from job_radar.obs import api as obs
from job_radar.poller.api import (
    HttpSettings,
    PoliteClient,
    PollRunSummary,
    check_pending_boards,
    poll_boards,
)
from job_radar.postings.api import PollSummary, announce_unclassified
from job_radar.rawstore.api import RawStore, S3RawStore, make_s3_client
from job_radar.scheduler.api import RESUME_EVERY, ScheduleSettings, due_summary
from job_radar.settings import (
    LlmSettings,
    RawStoreSettings,
    SettingsError,
    core_url_from_env,
    cv_path_from_env,
)

DEFAULT_MIN_INTERVAL_MINUTES = 10.0

ENV_FILE = Path(".env")
_EXPORT_PREFIX = re.compile(r"^export\s+")
_INLINE_COMMENT = re.compile(r"\s+#.*$")

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

Handler = Callable[[argparse.Namespace], int]


@contextmanager
def _engine() -> Iterator[Engine]:
    """An engine for the ``app_core`` role, closed afterwards."""
    engine = make_engine(core_url_from_env())
    try:
        yield engine
    finally:
        engine.dispose()


@contextmanager
def _database() -> Iterator[sessionmaker[Session]]:
    """A session factory for the ``app_core`` role; the engine is closed afterwards."""
    engine = make_engine(core_url_from_env())
    try:
        yield sessionmaker(engine)
    finally:
        engine.dispose()


def load_env_file(path: Path | None = None) -> None:
    """Fill unset environment variables from ``KEY=VALUE`` lines in ``path`` (``.env``).

    A variable that is already set wins, so Compose and ``make`` behave as before.
    A missing or unreadable file is skipped; blank lines and ``#`` comments are too.
    An unquoted value ends at a `` #`` comment; a quoted value is kept as written.
    """
    source = ENV_FILE if path is None else path
    try:
        lines = source.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return
    except (OSError, UnicodeDecodeError) as exc:
        logging.getLogger(__name__).warning("skipping %s (%s)", source, type(exc).__name__)
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = _EXPORT_PREFIX.sub("", key).strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = _INLINE_COMMENT.sub("", value)
        if key:
            os.environ.setdefault(key, value)


def _make_raw_store() -> RawStore:
    settings = RawStoreSettings.from_env()
    try:
        return S3RawStore(make_s3_client(settings), settings.bucket)
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise SettingsError(f"cannot set up the raw store ({type(exc).__name__})") from None


def _make_client() -> PoliteClient:
    return PoliteClient(HttpSettings())


def _now() -> datetime:
    return datetime.now(UTC)


def _techmap_repo(args: argparse.Namespace) -> TechmapRepo:
    url = os.environ.get("RADAR_TECHMAP_URL") or DEFAULT_TECHMAP_URL
    path = args.path or Path(os.environ.get("RADAR_TECHMAP_PATH") or DEFAULT_TECHMAP_PATH)
    return TechmapRepo(url, path)


def _sync_companies(args: argparse.Namespace) -> int:
    with _database() as session_factory, session_factory() as session:
        summary = sync_techmap(session, _techmap_repo(args), _now())
    print("sync-companies: " + " ".join(f"{k}={v}" for k, v in asdict(summary).items()))
    return EXIT_OK


def _companies_rebuild(args: argparse.Namespace) -> int:
    with _database() as session_factory, session_factory() as session:
        summary = rebuild_companies(session, _techmap_repo(args), _now())
    print("companies rebuild: " + " ".join(f"{k}={v}" for k, v in asdict(summary).items()))
    return EXIT_OK


def _check_boards(args: argparse.Namespace) -> int:
    with _database() as session_factory, _make_client() as client:
        results = check_pending_boards(session_factory, client, limit=args.limit)
    for result in results:
        score = "-" if result.score is None else f"{result.score:.0f}"
        print(
            f"board {result.board_id}: {result.outcome} score={score} "
            f"name={result.board_name!r} ({result.reason})"
        )
    print(f"checked {len(results)} boards")
    return EXIT_OK


def _print_board_result(board_id: int, summary: PollSummary | None) -> None:
    if summary is None:
        print(f"board {board_id}: failed (not polled)")
    else:
        print(
            f"board {board_id}: {summary.status} new={summary.new} "
            f"changed={summary.changed} closed={summary.closed}"
        )


def _poll(args: argparse.Namespace) -> int:
    obs.setup("cli")
    try:
        with _database() as session_factory:
            raw_store = _make_raw_store()
            total = _run_poll(args, session_factory, raw_store)
    finally:
        obs.shutdown()  # the process is short-lived: send what is still waiting
    print("poll: " + " ".join(f"{k}={v}" for k, v in asdict(total).items()))
    if total.polled > 0 and total.ok + total.not_modified == 0:
        return EXIT_FAILURE  # every board that was fetched failed or was refused
    return EXIT_OK


def _run_poll(
    args: argparse.Namespace, session_factory: sessionmaker[Session], raw_store: RawStore
) -> PollRunSummary:
    with _make_client() as client:
        return poll_boards(
            session_factory,
            client,
            raw_store,
            _now,
            ats=Ats(args.ats) if args.ats else None,
            board_ids=args.board,
            min_interval=timedelta(minutes=args.min_interval_minutes),
            limit=args.limit,
            on_result=_print_board_result,
        )


def _boards_list(args: argparse.Namespace) -> int:
    query = (
        select(AtsBoard, Company.name)
        .join(Company, Company.id == AtsBoard.company_id)
        .order_by(AtsBoard.id)
    )
    if args.status:
        query = query.where(AtsBoard.status == args.status)
    if args.ats:
        query = query.where(AtsBoard.ats == args.ats)
    with _database() as session_factory, session_factory() as session:
        rows = session.execute(query).all()
        for board, company in rows:
            score = "-" if board.match_score is None else f"{board.match_score:.0f}"
            print(f"{board.id}\t{board.ats}\t{board.token}\t{company}\t{board.status}\t{score}")
    return EXIT_OK


def _set_board_status(board_id: int, status: BoardStatus) -> int:
    with _database() as session_factory, session_factory() as session:
        try:
            before = set_board_status(session, board_id, status)
        except LookupError:
            print(f"unknown board id {board_id}", file=sys.stderr)
            return EXIT_FAILURE
        session.commit()
    print(f"board {board_id}: {before} -> {status.value}")
    return EXIT_OK


def _boards_approve(args: argparse.Namespace) -> int:
    return _set_board_status(args.board_id, BoardStatus.OK)


def _boards_reject(args: argparse.Namespace) -> int:
    return _set_board_status(args.board_id, BoardStatus.OFF)


def _every(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    return f"{minutes // 60} h" if minutes % 60 == 0 else f"{minutes} min"


def _schedule_show(args: argparse.Namespace) -> int:
    s = ScheduleSettings.from_env(require_redis=False)  # nothing here talks to the broker
    print(f"fast tier (watched companies): every {_every(s.fast_every)}")
    print(f"normal tier: every {_every(s.normal_every)}")
    print(f"stale tier: every {_every(s.stale_every)}")
    print(f"dispatcher: every {_every(s.dispatch_every)}")
    print(f"board checks: every {_every(s.check_every)}, per hiring system")
    print(f"company sync: daily at {s.sync_at} (Asia/Jerusalem)")
    rest = _every(s.resume_paused_after)
    print(f"paused boards: resumed after {rest}, checked every {_every(RESUME_EVERY)}")
    with _database() as session_factory, session_factory() as session:
        summary = due_summary(session, _now(), s)
    print(f"due now: {summary.due}")
    for queue, count in summary.queued.items():
        print(f"  {queue.value}: {count}")
    if summary.skipped_no_token:
        print(f"  comeet boards without a token (not sent): {summary.skipped_no_token}")
    return EXIT_OK


def _mcp(args: argparse.Namespace) -> int:
    # stdout belongs to the protocol: the logging set up in main() writes to stderr.
    from job_radar.mcp.server import serve  # imported here: the SDK is only needed by this command

    try:
        serve(core_url_from_env())
    except (SchemaMismatch, RuntimeError) as exc:
        print(f"mcp: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    return EXIT_OK


DEFAULT_MODEL_DIR = Path("var/models")


def _embed(args: argparse.Namespace) -> int:
    if args.download:
        try:
            download_model(args.model_dir)
        except DownloadError as exc:
            print(f"embed: {exc}", file=sys.stderr)
            return EXIT_FAILURE
        print(f"embed: model files ready in {args.model_dir} ({len(MODEL_FILES)} files)")
    cv_path = args.cv or cv_path_from_env()
    if cv_path is None:
        print(
            "embed: set RADAR_CV_PATH or pass --cv PATH (a .tex, .txt or .md file)", file=sys.stderr
        )
        return EXIT_USAGE
    try:
        cv_text(cv_path)  # fail on a bad CV before loading the model; nothing is written
        embedder = load_embedder(args.model_dir)
    except (CvError, ModelNotFound) as exc:
        print(f"embed: {exc}", file=sys.stderr)
        return EXIT_USAGE
    try:
        with _database() as session_factory:
            report = run_embed(session_factory, embedder, cv_path=cv_path)
    except CvError as exc:
        print(f"embed: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(
        f"embed: cv_embedded={report.cv_embedded} postings_embedded={report.postings_embedded} "
        f"postings_skipped={report.postings_skipped}"
    )
    return EXIT_OK


def _classify_missing(args: argparse.Namespace) -> int:
    with _database() as session_factory, session_factory() as session, session.begin():
        queued = announce_unclassified(session)
    print(f"classify-missing: queued={queued}; the relay and the classifier read them next")
    return EXIT_OK


def _classify_llm(args: argparse.Namespace) -> int:
    if args.export and args.import_path:
        print("classify-llm: use --export or --import, not both", file=sys.stderr)
        return EXIT_USAGE
    if args.import_path and not args.model:
        print("classify-llm: --import needs --model, the model that answered", file=sys.stderr)
        return EXIT_USAGE
    if args.model and not args.import_path:
        print("classify-llm: --model goes with --import", file=sys.stderr)
        return EXIT_USAGE
    counts = LlmCounts()
    if args.export:
        with _engine() as engine:
            written = export_prompts(engine, args.export, args.limit)
        print(f"classify-llm: exported {written} prompts to {args.export}")
        return EXIT_OK
    if args.import_path:
        try:
            with _engine() as engine:
                import_answers(engine, args.import_path, args.model, counts=counts)
        except OSError as exc:
            print(
                f"classify-llm: cannot read {args.import_path} ({type(exc).__name__})",
                file=sys.stderr,
            )
            return EXIT_USAGE
        _print_llm_counts(counts)
        return EXIT_OK
    try:
        settings = LlmSettings.from_env()
    except SettingsError as exc:
        print(
            f"classify-llm: {exc}. Set RADAR_LLM_BASE_URL and RADAR_LLM_MODEL (and "
            "RADAR_LLM_API_KEY for a hosted provider); nothing was sent.",
            file=sys.stderr,
        )
        return EXIT_USAGE
    client = ChatClient(settings)
    try:
        with _engine() as engine:
            run_llm(engine, client.complete, settings.model, args.limit, counts=counts)
    except LlmUnavailable as exc:
        _print_llm_counts(counts)
        print(f"classify-llm: stopped: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    except KeyboardInterrupt:
        _print_llm_counts(counts)
        print("classify-llm: interrupted; what was finished is saved", file=sys.stderr)
        return EXIT_FAILURE
    finally:
        client.close()
    _print_llm_counts(counts)
    return EXIT_OK


def _print_llm_counts(counts: LlmCounts) -> None:
    print(
        f"classify-llm: decided={counts.decided} undecided={counts.undecided} "
        f"rejected={counts.rejected} failed={counts.failed} skipped={counts.skipped}"
    )


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _non_negative_float(text: str) -> float:
    value = float(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be zero or more")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="job-radar", description="Job radar command line.")
    commands = parser.add_subparsers(dest="command", required=True)
    ats_choices = [ats.value for ats in Ats]

    sync = commands.add_parser("sync-companies", help="update companies and boards from techmap")
    sync.add_argument("--path", type=Path, help="where the techmap clone lives")
    sync.set_defaults(handler=_sync_companies)

    companies = commands.add_parser("companies", help="maintain company records")
    company_commands = companies.add_subparsers(dest="companies_command", required=True)
    rebuild = company_commands.add_parser(
        "rebuild", help="re-read the stored company files and repair the company records"
    )
    rebuild.add_argument("--path", type=Path, help="where the techmap clone lives")
    rebuild.set_defaults(handler=_companies_rebuild)

    check = commands.add_parser("check-boards", help="check the names of boards waiting for review")
    check.add_argument("--limit", type=_positive_int, help="check at most this many boards")
    check.set_defaults(handler=_check_boards)

    poll = commands.add_parser("poll", help="poll every pollable board once")
    poll.add_argument("--ats", choices=ats_choices)
    poll.add_argument("--board", type=_positive_int, nargs="+", help="only these board ids")
    poll.add_argument("--limit", type=_positive_int, help="poll at most this many boards")
    poll.add_argument(
        "--min-interval-minutes",
        type=_non_negative_float,
        default=DEFAULT_MIN_INTERVAL_MINUTES,
        help="skip boards polled more recently than this (default: %(default)s)",
    )
    poll.set_defaults(handler=_poll)

    schedule = commands.add_parser("schedule", help="show when polling runs")
    schedule_commands = schedule.add_subparsers(dest="schedule_command", required=True)
    show = schedule_commands.add_parser("show", help="print the timetable and the boards due now")
    show.set_defaults(handler=_schedule_show)

    mcp = commands.add_parser(
        "mcp", help="run the read-only MCP server over stdio (for AI clients)"
    )
    mcp.set_defaults(handler=_mcp)

    embed = commands.add_parser("embed", help="match postings to your CV (local embeddings)")
    embed.add_argument("--download", action="store_true", help="fetch the model files first")
    embed.add_argument("--cv", type=Path, help="the CV file (default: RADAR_CV_PATH)")
    embed.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR, help=argparse.SUPPRESS)
    embed.set_defaults(handler=_embed)

    classify_missing = commands.add_parser(
        "classify-missing", help="queue the open postings that were never classified"
    )
    classify_missing.set_defaults(handler=_classify_missing)

    classify_llm = commands.add_parser(
        "classify-llm", help="let a language model read the postings the rules left undecided"
    )
    classify_llm.add_argument("--limit", type=_positive_int, help="read at most this many postings")
    classify_llm.add_argument("--export", type=Path, help="write the prompts to this file; no call")
    classify_llm.add_argument(
        "--import", dest="import_path", type=Path, help="read answers from this file; no call"
    )
    classify_llm.add_argument("--model", help="the model that wrote the imported answers")
    classify_llm.set_defaults(handler=_classify_llm)

    boards = commands.add_parser("boards", help="list and review boards")
    board_commands = boards.add_subparsers(dest="boards_command", required=True)
    listing = board_commands.add_parser("list", help="list boards")
    listing.add_argument("--status", choices=[status.value for status in BoardStatus])
    listing.add_argument("--ats", choices=ats_choices)
    listing.set_defaults(handler=_boards_list)
    approve = board_commands.add_parser("approve", help="mark a board ok so it is polled")
    approve.add_argument("board_id", type=int)
    approve.set_defaults(handler=_boards_approve)
    reject = board_commands.add_parser("reject", help="switch a board off")
    reject.add_argument("board_id", type=int)
    reject.set_defaults(handler=_boards_reject)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command; returns the exit code (0 ok, 1 failure, 2 usage or settings)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    load_env_file()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse exits on bad usage and on --help
        return exc.code if isinstance(exc.code, int) else EXIT_OK
    handler: Handler = args.handler
    try:
        return handler(args)
    except SettingsError as exc:
        print(f"settings error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (TechmapSyncError, SyncAlreadyRunning) as exc:
        print(f"sync failed: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    except OperationalError:
        print("cannot reach the database", file=sys.stderr)
        return EXIT_FAILURE
    except (BotoCoreError, ClientError) as exc:
        print(f"storage error ({type(exc).__name__})", file=sys.stderr)
        return EXIT_USAGE
    except httpx.InvalidURL:
        print("a board URL is invalid", file=sys.stderr)
        return EXIT_USAGE
