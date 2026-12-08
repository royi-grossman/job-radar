"""Acceptance criteria 40-44: settings, compose, Makefile and the public surface.

Criterion 41's second half (stop and start the stack, data survives) and the
``make check`` half of 44 are manual checks. These tests need no Docker.
"""

import importlib
import importlib.util
import inspect
import re
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from job_radar.events import api
from job_radar.settings import EventSettings, SettingsError
from tests.conftest import ROOT

DEFAULTS: dict[str, Any] = {
    "kafka_bootstrap_servers": "localhost:9092",
    "topic_prefix": "",
    "relay_batch_size": 500,
    "relay_poll_seconds": 1.0,
    "delivery_timeout_seconds": 10.0,
    "health_check_seconds": 30.0,
    "max_attempts": 3,
    "dead_letter_streak_limit": 5,
    "retry_base_seconds": 60.0,
    "retry_max_seconds": 3600.0,
    "retry_limit_quota_seconds": 172800.0,
    "retry_limit_other_seconds": 21600.0,
}

# (environment variable, raw value, field, parsed value)
VARIABLES: list[tuple[str, str, str, Any]] = [
    ("RADAR_KAFKA_BOOTSTRAP_SERVERS", "kafka:9092", "kafka_bootstrap_servers", "kafka:9092"),
    ("RADAR_TOPIC_PREFIX", "t1a2b3c4.", "topic_prefix", "t1a2b3c4."),
    ("RADAR_RELAY_BATCH_SIZE", "10", "relay_batch_size", 10),
    ("RADAR_RELAY_POLL_SECONDS", "0.25", "relay_poll_seconds", 0.25),
    ("RADAR_DELIVERY_TIMEOUT_SECONDS", "5", "delivery_timeout_seconds", 5.0),
    ("RADAR_HEALTH_CHECK_SECONDS", "0", "health_check_seconds", 0.0),
    ("RADAR_CONSUMER_MAX_ATTEMPTS", "7", "max_attempts", 7),
    ("RADAR_DEAD_LETTER_STREAK_LIMIT", "2", "dead_letter_streak_limit", 2),
    ("RADAR_RETRY_BASE_SECONDS", "1.5", "retry_base_seconds", 1.5),
    ("RADAR_RETRY_MAX_SECONDS", "90", "retry_max_seconds", 90.0),
    ("RADAR_RETRY_LIMIT_QUOTA_SECONDS", "1000", "retry_limit_quota_seconds", 1000.0),
    ("RADAR_RETRY_LIMIT_OTHER_SECONDS", "100", "retry_limit_other_seconds", 100.0),
]

COUNT_VARIABLES = [
    "RADAR_RELAY_BATCH_SIZE",
    "RADAR_CONSUMER_MAX_ATTEMPTS",
    "RADAR_DEAD_LETTER_STREAK_LIMIT",
]
SECONDS_VARIABLES = [
    "RADAR_RELAY_POLL_SECONDS",
    "RADAR_DELIVERY_TIMEOUT_SECONDS",
    "RADAR_HEALTH_CHECK_SECONDS",
    "RADAR_RETRY_BASE_SECONDS",
    "RADAR_RETRY_MAX_SECONDS",
    "RADAR_RETRY_LIMIT_QUOTA_SECONDS",
    "RADAR_RETRY_LIMIT_OTHER_SECONDS",
]


# ------------------------------------------------------------------ criterion 40


def test_ac40_empty_environment_gives_the_documented_defaults() -> None:
    assert asdict(EventSettings.from_env({})) == DEFAULTS


def test_ac40_empty_values_use_the_defaults() -> None:
    env = {name: "" for name, _, _, _ in VARIABLES}
    assert asdict(EventSettings.from_env(env)) == DEFAULTS


@pytest.mark.parametrize(("variable", "raw", "field", "parsed"), VARIABLES)
def test_ac40_each_variable_is_read_with_the_right_type(
    variable: str, raw: str, field: str, parsed: Any
) -> None:
    value = asdict(EventSettings.from_env({variable: raw}))[field]
    assert value == parsed
    assert type(value) is type(parsed)
    others = {
        k: v for k, v in asdict(EventSettings.from_env({variable: raw})).items() if k != field
    }
    assert others == {k: v for k, v in DEFAULTS.items() if k != field}


def test_ac40_without_an_argument_the_process_environment_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RADAR_RELAY_BATCH_SIZE", "7")
    monkeypatch.setenv("RADAR_TOPIC_PREFIX", "p.")
    settings = EventSettings.from_env()
    assert settings.relay_batch_size == 7
    assert settings.topic_prefix == "p."


@pytest.mark.parametrize("value", ["abc", "0", "-3"])
@pytest.mark.parametrize("variable", COUNT_VARIABLES)
def test_ac40_a_bad_count_raises_and_names_the_variable(variable: str, value: str) -> None:
    with pytest.raises(SettingsError, match=variable):
        EventSettings.from_env({variable: value})


@pytest.mark.parametrize("value", ["abc", "-1", "nan"])
@pytest.mark.parametrize("variable", SECONDS_VARIABLES)
def test_ac40_a_bad_duration_raises_and_names_the_variable(variable: str, value: str) -> None:
    with pytest.raises(SettingsError, match=variable):
        EventSettings.from_env({variable: value})


def test_ac40_one_is_a_valid_count() -> None:
    assert EventSettings.from_env({"RADAR_RELAY_BATCH_SIZE": "1"}).relay_batch_size == 1


# ------------------------------------------------------------------ criterion 41 (compose)


def _compose() -> dict[str, Any]:
    yaml: Any = importlib.import_module("yaml")
    loaded = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _environment(service: dict[str, Any]) -> dict[str, str]:
    raw = service.get("environment", {})
    if isinstance(raw, list):
        return dict(item.split("=", 1) for item in raw)
    return {key: str(value) for key, value in raw.items()}


def test_ac41_kafka_data_is_on_a_named_volume_at_the_log_dir() -> None:
    compose = _compose()
    kafka = compose["services"]["kafka"]
    log_dir = _environment(kafka)["KAFKA_LOG_DIRS"]
    mounts = [str(v) for v in kafka["volumes"]]
    assert f"kafkadata:{log_dir}" in mounts
    assert "kafkadata" in compose["volumes"]


def test_ac41_topic_auto_creation_is_off() -> None:
    kafka = _compose()["services"]["kafka"]
    assert _environment(kafka)["KAFKA_AUTO_CREATE_TOPICS_ENABLE"].lower() == "false"


def test_ac41_healthcheck_uses_the_binary_that_exists_in_the_image() -> None:
    check = _compose()["services"]["kafka"]["healthcheck"]["test"]
    command = check if isinstance(check, str) else " ".join(check)
    assert "/opt/kafka/bin/kafka-broker-api-versions.sh" in command


def test_ac41_every_published_port_binds_to_localhost() -> None:
    ports = [
        (name, port)
        for name, service in _compose()["services"].items()
        for port in service.get("ports", [])
    ]
    assert any(name == "kafka" for name, _ in ports)
    for name, port in ports:
        host_ip = port.get("host_ip") if isinstance(port, dict) else str(port).split(":")[0]
        assert host_ip == "127.0.0.1", f"{name}: {port}"


# ------------------------------------------------------------------ criterion 42 (repository)

# Built from parts so this file does not contain the strings it searches for.
FORBIDDEN_WORDS = ["sea" + "glass", "bypass" + "_idempotency"]


@pytest.mark.parametrize("word", FORBIDDEN_WORDS)
def test_ac42_tracked_files_do_not_contain_the_removed_names(word: str) -> None:
    done = subprocess.run(
        ["git", "grep", "-i", "-l", word],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, f"found in: {done.stdout}"


def test_ac42_no_tracked_file_is_named_after_the_removed_marker() -> None:
    done = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    assert [p for p in done.stdout.splitlines() if FORBIDDEN_WORDS[0] in p.lower()] == []


def _makefile() -> str:
    return (ROOT / "Makefile").read_text(encoding="utf-8")


def _recipe(target: str) -> str:
    """The target's line (with prerequisites) and its tab-indented recipe lines."""
    lines = _makefile().splitlines()
    pattern = rf"{re.escape(target)}\s*:"
    start = next((i for i, line in enumerate(lines) if re.match(pattern, line)), None)
    assert start is not None, f"Makefile has no target {target!r}"
    block = [lines[start]]
    for line in lines[start + 1 :]:
        if not line.startswith(("\t", " ")) and line.strip():
            break
        block.append(line)
    return "\n".join(block)


def test_ac42_makefile_has_the_new_targets_running_existing_modules() -> None:
    expected = {
        "init-events": "job_radar.events.topics",
        "relay": "job_radar.events.relay",
        "redrive": "job_radar.events.redrive",
    }
    for target, module in expected.items():
        recipe = _recipe(target)
        assert f"python -m {module}" in recipe, recipe
        assert importlib.util.find_spec(module) is not None
    assert "$(TOPIC)" in _recipe("redrive")


def test_ac42_up_runs_init_events_after_migrate() -> None:
    recipe = _recipe("up")
    assert "init-events" in recipe
    assert recipe.index("init-events") > recipe.index("migrate")


def test_ac42_the_replay_command_is_gone_and_phony_lists_only_real_targets() -> None:
    makefile = _makefile()
    assert "replay-classifier" not in makefile
    targets = set(re.findall(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", makefile, re.MULTILINE))
    phony: set[str] = set()
    for line in re.findall(r"^\.PHONY\s*:(.*)$", makefile, re.MULTILINE):
        phony |= set(line.split())
    assert phony <= targets, sorted(phony - targets)


def test_ac42_env_example_documents_the_bootstrap_address() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "RADAR_KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:9092" in lines


# ------------------------------------------------------------------ criterion 43 (public surface)

PUBLIC_NAMES = {
    "Topic",
    "TopicSpec",
    "TOPIC_SPECS",
    "kafka_topic",
    "retry_topic",
    "dlq_topic",
    "ensure_topics",
    "PAYLOAD_VERSION",
    "ALLOWED_FIELDS",
    "enqueue",
    "enqueue_many",  # added by task 05 (batched outbox insert)
    "RELAY_LOCK_ID",
    "RelayResult",
    "make_producer",
    "relay_once",
    "run_relay",
    "Event",
    "TemporaryKind",
    "TemporaryError",
    "Handler",
    "ConsumerSpec",
    "Outcome",
    "ConsumerRunner",
    "redrive",
    "delete_published_outbox",
    "delete_processed_events",
}
# The spec lists these in job_radar.settings; whether api re-exports them is not stated.
MAY_BE_EXPORTED = {"EventSettings", "SettingsError"}


def test_ac43_api_exports_exactly_the_public_names_of_the_spec() -> None:
    names = list(api.__all__)
    assert len(names) == len(set(names))
    assert set(names) >= PUBLIC_NAMES, sorted(PUBLIC_NAMES - set(names))
    assert set(names) <= PUBLIC_NAMES | MAY_BE_EXPORTED, sorted(
        set(names) - PUBLIC_NAMES - MAY_BE_EXPORTED
    )
    for name in names:
        assert hasattr(api, name), name


def _signatures(obj: Any) -> list[tuple[str, inspect.Signature]]:
    if inspect.isclass(obj):
        # Only constructors the class defines itself (not Enum's or object's).
        found = (
            [(f"{obj.__name__}.__init__", inspect.signature(obj.__init__))]
            if "__init__" in vars(obj)
            else []
        )
        for attr, member in vars(obj).items():
            if inspect.isfunction(member) and not attr.startswith("_"):
                found.append((f"{obj.__name__}.{attr}", inspect.signature(member)))
        return found
    if inspect.isfunction(obj):
        return [(obj.__name__, inspect.signature(obj))]
    return []


def test_ac43_no_public_function_takes_a_catch_all_keyword_argument() -> None:
    checked = 0
    for name in api.__all__:
        for label, signature in _signatures(getattr(api, name)):
            checked += 1
            kinds = {p.kind for p in signature.parameters.values()}
            assert inspect.Parameter.VAR_KEYWORD not in kinds, label
    assert checked > 10


# ------------------------------------------------------------------ criterion 44 (CI)


def test_ac44_ci_runs_the_whole_suite_and_requires_docker() -> None:
    yaml: Any = importlib.import_module("yaml")
    workflow = yaml.safe_load(Path(ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    steps = [s for job in workflow["jobs"].values() for s in job["steps"]]
    pytest_steps = [s for s in steps if "pytest" in str(s.get("run", ""))]
    assert pytest_steps
    for step in pytest_steps:
        assert str(step.get("env", {}).get("RADAR_REQUIRE_DOCKER")) == "1"
        command = str(step["run"])
        assert "--ignore" not in command
        assert " -k " not in command
        assert "deselect" not in command
