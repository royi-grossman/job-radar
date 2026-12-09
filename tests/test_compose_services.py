import re
from pathlib import Path
from typing import Any

import pytest
import yaml

COMPOSE_PATH = Path(__file__).resolve().parent.parent / "compose.yaml"

WORKER_QUEUES = {
    "worker-greenhouse": "poll.greenhouse",
    "worker-comeet": "poll.comeet",
    "worker-lever": "poll.lever",
    "worker-control": "control",
}
SCHEDULER_SERVICES = (*WORKER_QUEUES, "beat", "relay")
INFRA_SERVICES = ("db", "s3", "kafka", "redis")
SECRET_KEY_PATTERN = re.compile(r"PASSWORD|SECRET|KEY|TOKEN", re.IGNORECASE)
URL_CREDENTIALS_PATTERN = re.compile(r"://[^/\s:@$]+:[^/\s@]+@")
NOT_SECRET_KEYS = frozenset({"CLUSTER_ID"})


@pytest.fixture(scope="module")
def services() -> dict[str, dict[str, Any]]:
    loaded = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    result: dict[str, dict[str, Any]] = loaded["services"]
    return result


def _command(service: dict[str, Any]) -> list[str]:
    command = service["command"]
    assert isinstance(command, list)
    return [str(part) for part in command]


def _environment(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        pairs = (item.split("=", 1) for item in env)
        return {pair[0]: pair[1] if len(pair) > 1 else "" for pair in pairs}
    return {str(key): "" if value is None else str(value) for key, value in env.items()}


def _flag_value(command: list[str], flag: str) -> list[str]:
    return [command[i + 1] for i, part in enumerate(command[:-1]) if part == flag]


def test_every_scheduler_service_exists_in_scheduler_profile_only(
    services: dict[str, dict[str, Any]],
) -> None:
    for name in SCHEDULER_SERVICES:
        assert name in services, name
        assert services[name]["profiles"] == ["scheduler"], name


def test_infrastructure_services_are_in_no_profile(
    services: dict[str, dict[str, Any]],
) -> None:
    for name in INFRA_SERVICES:
        assert name in services, name
        assert not services[name].get("profiles"), name


def test_scheduler_commands_use_exec_form(services: dict[str, dict[str, Any]]) -> None:
    for name in SCHEDULER_SERVICES:
        assert isinstance(services[name]["command"], list), name


def test_each_worker_consumes_exactly_its_queue_with_one_process(
    services: dict[str, dict[str, Any]],
) -> None:
    for name, queue in WORKER_QUEUES.items():
        command = _command(services[name])
        assert command[:5] == ["celery", "-A", "job_radar.scheduler.app", "worker", "-Q"], name
        assert _flag_value(command, "-Q") == [queue], name
        assert _flag_value(command, "-c") == ["1"], name
        assert _flag_value(command, "-n") == [f"{name.removeprefix('worker-')}@%h"], name


def test_workers_do_not_use_the_solo_pool(services: dict[str, dict[str, Any]]) -> None:
    for name in WORKER_QUEUES:
        command = _command(services[name])
        assert "solo" not in command, name
        assert "--pool=solo" not in command, name


def test_each_queue_is_consumed_by_exactly_one_worker(
    services: dict[str, dict[str, Any]],
) -> None:
    consumed: list[str] = []
    for service in services.values():
        command = service.get("command")
        if isinstance(command, list) and "worker" in command and "-Q" in command:
            consumed.extend(_flag_value([str(p) for p in command], "-Q"))
    assert sorted(consumed) == sorted(WORKER_QUEUES.values())


def test_exactly_one_service_runs_beat(services: dict[str, dict[str, Any]]) -> None:
    beat_services = [
        name
        for name, service in services.items()
        if isinstance(service.get("command"), list) and "beat" in service["command"]
    ]
    assert beat_services == ["beat"]


def test_beat_command_keeps_schedule_file_in_tmp(
    services: dict[str, dict[str, Any]],
) -> None:
    command = _command(services["beat"])
    assert command[:4] == ["celery", "-A", "job_radar.scheduler.app", "beat"]
    assert _flag_value(command, "--schedule") == ["/tmp/celerybeat-schedule"]


def test_beat_is_not_scaled(services: dict[str, dict[str, Any]]) -> None:
    beat = services["beat"]
    assert "scale" not in beat
    assert "replicas" not in (beat.get("deploy") or {})


def test_relay_runs_the_relay_module(services: dict[str, dict[str, Any]]) -> None:
    assert _command(services["relay"]) == ["python", "-m", "job_radar.events.relay"]


def test_scheduler_services_publish_no_ports(
    services: dict[str, dict[str, Any]],
) -> None:
    for name in SCHEDULER_SERVICES:
        assert not services[name].get("ports"), name


def test_secret_values_are_never_literals(services: dict[str, dict[str, Any]]) -> None:
    for name, service in services.items():
        for key, value in _environment(service).items():
            if key in NOT_SECRET_KEYS:
                continue
            if SECRET_KEY_PATTERN.search(key) and value:
                assert value.startswith("${"), f"{name}.{key} is a literal secret"
            if URL_CREDENTIALS_PATTERN.search(value):
                assert "${" in value.split("@", 1)[0], f"{name}.{key} embeds credentials"


def test_compose_file_has_no_inline_password_in_urls() -> None:
    text = COMPOSE_PATH.read_text(encoding="utf-8")
    for match in URL_CREDENTIALS_PATTERN.finditer(text):
        assert "${" in match.group(0), match.group(0)
