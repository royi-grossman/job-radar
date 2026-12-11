"""The classifier service in Compose and its Makefile targets."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SERVICES_ALLOWED_BY_CLASSIFY = {"relay", "classifier"}
ALL_SERVICES_PATTERN = re.compile(r"\b(db|s3|kafka|redis|beat|worker-[a-z]+)\b")


@pytest.fixture(scope="module")
def services() -> dict[str, dict[str, Any]]:
    loaded = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    result: dict[str, dict[str, Any]] = loaded["services"]
    return result


def _environment(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        pairs = (item.split("=", 1) for item in env)
        return {pair[0]: pair[1] if len(pair) > 1 else "" for pair in pairs}
    return {str(key): "" if value is None else str(value) for key, value in env.items()}


def _recipe(target: str) -> list[str]:
    lines = (ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{target}:"))
    recipe: list[str] = []
    for line in lines[start + 1 :]:
        if not line.startswith("\t"):
            break
        recipe.append(line.strip())
    return recipe


def test_classifier_is_a_scheduler_profile_service(services: dict[str, dict[str, Any]]) -> None:
    assert services["classifier"]["profiles"] == ["scheduler"]


def test_classifier_runs_the_consumer_module_in_exec_form(
    services: dict[str, dict[str, Any]],
) -> None:
    assert services["classifier"]["command"] == ["python", "-m", "job_radar.classify.consumer"]


def test_classifier_uses_the_core_role_and_publishes_no_host_ports(
    services: dict[str, dict[str, Any]],
) -> None:
    classifier = services["classifier"]
    env = _environment(classifier)
    assert "radar_core" in env["RADAR_DB_CORE_URL"]
    assert env["RADAR_KAFKA_BOOTSTRAP_SERVERS"] == "kafka:9092"
    assert not classifier.get("ports")
    assert not any("API" in key and "URL" in key for key in env)


def test_classifier_waits_for_healthy_db_and_kafka(services: dict[str, dict[str, Any]]) -> None:
    depends = services["classifier"]["depends_on"]
    assert set(depends) == {"db", "kafka"}
    assert all(item["condition"] == "service_healthy" for item in depends.values())


def test_classifier_shares_the_image_and_environment_of_the_relay(
    services: dict[str, dict[str, Any]],
) -> None:
    relay, classifier = services["relay"], services["classifier"]
    assert classifier.get("image") == relay.get("image")
    assert _environment(classifier) == _environment(relay)
    assert classifier.get("volumes") == relay.get("volumes")


def test_classify_up_starts_only_the_relay_and_the_classifier() -> None:
    recipe = " ".join(_recipe("classify-up"))
    assert "--profile scheduler" in recipe
    assert "up" in recipe
    assert "-d" in recipe
    assert "relay" in recipe
    assert "classifier" in recipe
    assert ALL_SERVICES_PATTERN.search(recipe) is None
    assert "beat" not in recipe


def test_classify_down_stops_only_the_relay_and_the_classifier() -> None:
    recipe = " ".join(_recipe("classify-down"))
    assert "--profile scheduler" in recipe
    assert "relay" in recipe
    assert "classifier" in recipe
    assert ALL_SERVICES_PATTERN.search(recipe) is None
    assert " down" not in f" {recipe}".replace("--profile scheduler", "")


def test_scheduler_up_still_starts_everything_in_the_profile() -> None:
    recipe = " ".join(_recipe("scheduler-up"))
    assert "--profile scheduler up -d" in recipe
    assert "relay" not in recipe  # no service list: all of them, the classifier included


def test_scheduler_service_list_includes_the_classifier() -> None:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(r"^SCHEDULER_SERVICES\s*=\s*(.*)$", text, re.MULTILINE)
    assert match is not None
    assert "classifier" in match.group(1).split()


def test_new_targets_are_phony_and_documented() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    phony = " ".join(line for line in makefile.splitlines() if line.startswith(".PHONY"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for target in ("classify-up", "classify-down"):
        assert target in phony.split()
        assert f"make {target}" in readme or f"`{target}`" in readme
