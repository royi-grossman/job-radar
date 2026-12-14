"""Checks of the Helm chart that need no cluster, in the style of test_compose_services.py.

Rendering needs the ``helm`` binary: without it those tests are skipped, unless
``RADAR_REQUIRE_HELM=1`` (set in the Kubernetes workflow), which turns the skip into a failure.
"""

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CHART_PATH = "deploy/helm/job-radar"
CHART = ROOT / CHART_PATH
CI_VALUES = {name: f"{CHART_PATH}/ci/{name}.yaml" for name in ("external", "polling", "kind")}

SECRET_KEY_PATTERN = re.compile(r"PASSWORD|SECRET|KEY|TOKEN", re.IGNORECASE)
URL_CREDENTIALS_PATTERN = re.compile(r"://[^/\s:@$]+:[^/\s@]+@")
WORKERS = {
    "greenhouse": "poll.greenhouse",
    "comeet": "poll.comeet",
    "lever": "poll.lever",
    "control": "control",
}
INFRA_COMPONENTS = {"postgres", "kafka", "s3", "redis"}

Docs = list[dict[str, Any]]


def _helm() -> str:
    found = shutil.which("helm")
    if found is None:
        if os.environ.get("RADAR_REQUIRE_HELM") == "1":
            pytest.fail("helm is required but not installed")
        pytest.skip("helm is not installed")
    return found


def render(*value_files: str, sets: tuple[str, ...] = ()) -> Docs:
    command = [_helm(), "template", "rel", CHART_PATH, "--namespace", "radar"]
    for path in value_files:
        command += ["--values", path]
    for item in sets:
        command += ["--set", item]
    done = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    )
    assert done.returncode == 0, done.stderr
    return [doc for doc in yaml.safe_load_all(done.stdout) if doc]


@pytest.fixture(scope="module")
def default() -> Docs:
    return render()


@pytest.fixture(scope="module")
def polling() -> Docs:
    return render(CI_VALUES["polling"])


@pytest.fixture(scope="module")
def external() -> Docs:
    return render(CI_VALUES["external"])


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture(scope="module")
def values() -> dict[str, Any]:
    loaded = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _of_kind(docs: Docs, kind: str) -> Docs:
    return [doc for doc in docs if doc["kind"] == kind]


def _component(doc: dict[str, Any]) -> str:
    return str(doc["metadata"]["labels"]["app.kubernetes.io/component"])


def _deployments(docs: Docs) -> dict[str, dict[str, Any]]:
    return {_component(doc): doc for doc in _of_kind(docs, "Deployment")}


def _app_deployments(docs: Docs) -> dict[str, dict[str, Any]]:
    return {k: v for k, v in _deployments(docs).items() if k not in INFRA_COMPONENTS}


def _pod_spec(doc: dict[str, Any]) -> dict[str, Any]:
    spec = doc["spec"]["template"]["spec"]
    assert isinstance(spec, dict)
    return spec


def _containers(doc: dict[str, Any]) -> Iterator[dict[str, Any]]:
    pod = _pod_spec(doc)
    yield from pod.get("initContainers", [])
    yield from pod["containers"]


# ---------------------------------------------------------------- without helm


def test_infrastructure_images_are_the_ones_of_the_compose_file(
    values: dict[str, Any], compose: dict[str, Any]
) -> None:
    services = compose["services"]
    infra = values["infra"]
    assert infra["postgres"]["image"] == services["db"]["image"]
    assert infra["kafka"]["image"] == services["kafka"]["image"]
    assert infra["redis"]["image"] == services["redis"]["image"]
    assert infra["seaweedfs"]["image"] == services["s3"]["image"]


def test_the_role_setup_is_the_one_of_the_compose_file() -> None:
    for name, source in (
        ("roles.sql", ROOT / "deploy/postgres/roles.sql"),
        ("10-roles.sh", ROOT / "deploy/postgres/init/10-roles.sh"),
    ):
        assert (CHART / "files" / name).read_bytes() == source.read_bytes(), name


def test_values_hold_no_password_and_polling_is_off(values: dict[str, Any]) -> None:
    assert values["polling"]["enabled"] is False
    assert values["infra"]["enabled"] is True
    assert values["secrets"]["existingSecret"] == ""
    assert all(value == "" for value in values["secrets"]["values"].values())
    assert values["api"]["autoscaling"]["enabled"] is False
    assert not URL_CREDENTIALS_PATTERN.search((CHART / "values.yaml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- rendered


def test_a_default_install_deploys_no_beat_and_no_poller(default: Docs) -> None:
    names = set(_deployments(default))
    assert names == {"api", "relay", "classifier", *(INFRA_COMPONENTS - {"redis"})}
    for doc in _of_kind(default, "Deployment"):
        for container in _pod_spec(doc)["containers"]:
            assert "celery" not in container.get("command", []), _component(doc)
    config = next(doc for doc in _of_kind(default, "ConfigMap") if _component(doc) == "config")
    assert "RADAR_REDIS_URL" not in config["data"]


def test_the_relay_is_one_replaced_pod(default: Docs) -> None:
    relay = _deployments(default)["relay"]
    assert relay["spec"]["replicas"] == 1
    assert relay["spec"]["strategy"] == {"type": "Recreate"}


def test_beat_and_each_worker_are_one_replaced_pod(polling: Docs) -> None:
    deployments = _deployments(polling)
    beat = deployments["beat"]
    assert beat["spec"]["replicas"] == 1
    assert beat["spec"]["strategy"] == {"type": "Recreate"}
    command = _pod_spec(beat)["containers"][0]["command"]
    assert command[:4] == ["celery", "-A", "job_radar.scheduler.app", "beat"]
    beats = [
        name
        for name, doc in deployments.items()
        if "beat" in _pod_spec(doc)["containers"][0].get("command", [])
    ]
    assert beats == ["beat"]
    for system in WORKERS:
        worker = deployments[f"worker-{system}"]
        assert worker["spec"]["replicas"] == 1, system
        assert worker["spec"]["strategy"] == {"type": "Recreate"}, system


def test_each_queue_is_consumed_by_exactly_one_worker_with_one_process(polling: Docs) -> None:
    consumed: list[str] = []
    for name, doc in _deployments(polling).items():
        if not name.startswith("worker-"):
            continue
        command = _pod_spec(doc)["containers"][0]["command"]
        assert command[:5] == ["celery", "-A", "job_radar.scheduler.app", "worker", "-Q"]
        consumed.append(command[5])
        assert command[command.index("-c") + 1] == "1", name
        assert "-P" not in command
    assert sorted(consumed) == sorted(WORKERS.values())


def test_workers_get_the_grace_time_of_the_compose_file(
    polling: Docs, compose: dict[str, Any]
) -> None:
    seconds = {
        int(str(compose["services"][f"worker-{system}"]["stop_grace_period"]).removesuffix("s"))
        for system in WORKERS
    }
    assert seconds == {60}
    for system in WORKERS:
        worker = _pod_spec(_deployments(polling)[f"worker-{system}"])
        assert worker["terminationGracePeriodSeconds"] == 60


def test_the_polling_services_get_a_broker_and_the_control_worker_a_techmap_folder(
    polling: Docs,
) -> None:
    config = next(doc for doc in _of_kind(polling, "ConfigMap") if _component(doc) == "config")
    assert config["data"]["RADAR_REDIS_URL"].startswith("redis://")
    assert "redis" in _deployments(polling)
    control = _pod_spec(_deployments(polling)["worker-control"])
    assert any(v["name"] == "techmap" for v in control["volumes"])


def test_the_config_map_holds_no_secret(default: Docs, polling: Docs, external: Docs) -> None:
    for docs in (default, polling, external):
        for config in _of_kind(docs, "ConfigMap"):
            for key, value in (config.get("data") or {}).items():
                if key.endswith((".py", ".sh", ".sql")):
                    continue
                assert not SECRET_KEY_PATTERN.search(key), key
                assert not URL_CREDENTIALS_PATTERN.search(str(value)), key


def test_database_urls_take_their_password_from_the_secret(polling: Docs) -> None:
    for doc in _app_deployments(polling).values():
        for container in _containers(doc):
            env = {item["name"]: item for item in container.get("env") or []}
            for name, item in env.items():
                if name.endswith("_URL") and "postgresql" in item["value"]:
                    password_var = re.search(r"\$\((\w+)\)@", item["value"])
                    assert password_var is not None, name
                    assert "secretKeyRef" in env[password_var.group(1)]["valueFrom"], name
                    # The variable is defined before the URL that uses it.
                    assert list(env).index(password_var.group(1)) < list(env).index(name)


def test_the_secret_is_generated_without_a_default_password(default: Docs) -> None:
    (secret,) = _of_kind(default, "Secret")
    assert set(secret["data"]) == {
        "postgres-password",
        "core-password",
        "api-password",
        "s3-access-key",
        "s3-secret-key",
    }
    assert all(value for value in secret["data"].values())
    assert "change-me" not in yaml.safe_dump(default)


def test_an_existing_secret_is_used_and_none_is_created() -> None:
    docs = render(sets=("secrets.existingSecret=mine",))
    assert not _of_kind(docs, "Secret")
    for doc in _of_kind(docs, "Deployment"):
        for container in _containers(doc):
            for item in container.get("env") or []:
                if "secretKeyRef" in item.get("valueFrom", {}):
                    assert item["valueFrom"]["secretKeyRef"]["name"] == "mine"


def test_every_application_pod_is_locked_down(polling: Docs) -> None:
    pods = [*_app_deployments(polling).values(), *_of_kind(polling, "Job")]
    pods += [doc for doc in polling if doc["kind"] == "Pod"]
    assert len(pods) >= 11
    for doc in pods:
        pod = doc["spec"]["template"]["spec"] if "template" in doc["spec"] else doc["spec"]
        assert pod["automountServiceAccountToken"] is False
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["securityContext"]["runAsUser"] == 10001
        assert pod["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
        for container in [*pod.get("initContainers", []), *pod["containers"]]:
            context = container["securityContext"]
            assert context["allowPrivilegeEscalation"] is False
            assert context["readOnlyRootFilesystem"] is True
            assert context["capabilities"] == {"drop": ["ALL"]}
            assert container["resources"]["requests"]["memory"]
            assert container["resources"]["limits"]["memory"]


def test_the_api_has_separate_readiness_and_liveness_probes(default: Docs) -> None:
    container = _pod_spec(_deployments(default)["api"])["containers"][0]
    readiness, liveness = container["readinessProbe"], container["livenessProbe"]
    assert readiness["httpGet"]["path"] == "/api/v1/health"
    # The probe asks as `localhost`, so the API's host check stays closed to the pod address.
    assert {"name": "Host", "value": "localhost"} in readiness["httpGet"]["httpHeaders"]
    assert liveness != readiness
    assert "httpGet" not in liveness  # a database outage must not restart the API
    assert "startupProbe" in container


def test_the_api_answers_to_its_service_name_and_not_to_every_host(default: Docs) -> None:
    api = _pod_spec(_deployments(default)["api"])["containers"][0]
    env = {item["name"]: item.get("value") for item in api["env"]}
    hosts = env["RADAR_API_ALLOWED_HOSTS"].split(",")
    assert "rel-job-radar" in hosts
    assert "localhost" in hosts
    assert not any("*" in host or host == "" for host in hosts)


def test_the_api_scales_only_when_asked(default: Docs, polling: Docs) -> None:
    assert not _of_kind(default, "HorizontalPodAutoscaler")
    assert _deployments(default)["api"]["spec"]["replicas"] == 1
    (hpa,) = _of_kind(polling, "HorizontalPodAutoscaler")
    assert hpa["spec"]["scaleTargetRef"]["name"] == "rel-job-radar-api"
    assert "replicas" not in _deployments(polling)["api"]["spec"]


def test_application_pods_wait_for_the_migrated_database(polling: Docs) -> None:
    for name, doc in _app_deployments(polling).items():
        if name == "beat":
            continue
        init = _pod_spec(doc)["initContainers"][0]
        assert init["command"][:2] == ["python", "/scripts/wait_ready.py"], name
        assert "schema" in init["command"], name
    for name in ("relay", "classifier"):
        assert "topics" in _pod_spec(_deployments(polling)[name])["initContainers"][0]["command"]


def test_the_jobs_are_ordinary_resources_named_by_their_content(default: Docs) -> None:
    jobs = {_component(doc): doc for doc in _of_kind(default, "Job")}
    assert set(jobs) == {"migrate", "setup"}
    for doc in jobs.values():
        assert "annotations" not in doc["metadata"] or "helm.sh/hook" not in str(
            doc["metadata"]["annotations"]
        )
    again = render()
    assert {d["metadata"]["name"] for d in _of_kind(again, "Job")} == {
        d["metadata"]["name"] for d in jobs.values()
    }
    other_image = render(sets=("image.tag=other",))
    assert {d["metadata"]["name"] for d in _of_kind(other_image, "Job")}.isdisjoint(
        d["metadata"]["name"] for d in jobs.values()
    )


def test_a_changed_setting_gives_new_jobs(default: Docs) -> None:
    def names(docs: Docs) -> set[str]:
        return {str(job["metadata"]["name"]) for job in _of_kind(docs, "Job")}

    for setting in ("kafka.topicPrefix=next.", "s3.bucket=other", "image.tag=v2"):
        assert names(default).isdisjoint(names(render(sets=(setting,)))), setting


def test_names_fit_kubernetes_when_the_release_name_is_long() -> None:
    docs = render(CI_VALUES["polling"], sets=(f"fullnameOverride={'a' * 60}",))

    assert max(len(str(doc["metadata"]["name"])) for doc in docs) <= 63


def test_infrastructure_pods_use_the_default_seccomp_profile(polling: Docs) -> None:
    for name, deployment in _deployments(polling).items():
        if name in INFRA_COMPONENTS:
            profile = _pod_spec(deployment)["securityContext"]["seccompProfile"]
            assert profile == {"type": "RuntimeDefault"}, name


def test_there_is_a_test_pod_that_checks_the_health_endpoint(default: Docs) -> None:
    (pod,) = [doc for doc in default if doc["kind"] == "Pod"]
    assert pod["metadata"]["annotations"]["helm.sh/hook"] == "test"
    command = pod["spec"]["containers"][0]["command"]
    assert "http://rel-job-radar:8000/api/v1/health" in command[-1]


def test_with_your_own_services_no_infrastructure_is_deployed(external: Docs) -> None:
    assert not INFRA_COMPONENTS & set(_deployments(external)) - {"redis"}
    assert "redis" not in _deployments(external)
    config = next(doc for doc in _of_kind(external, "ConfigMap") if _component(doc) == "config")
    assert config["data"]["RADAR_S3_ENDPOINT"] == "http://s3.example.internal:8333"
    assert config["data"]["RADAR_KAFKA_BOOTSTRAP_SERVERS"] == "kafka.example.internal:9092"
    assert config["data"]["RADAR_REDIS_URL"] == "redis://redis.example.internal:6379/0"
    api = _pod_spec(_deployments(external)["api"])["containers"][0]
    url = next(i["value"] for i in api["env"] if i["name"] == "RADAR_DB_API_URL")
    assert "@db.example.internal:5432/radar" in url


def test_with_your_own_services_the_credentials_must_be_given() -> None:
    sets = ["infra.enabled=false", "database.host=db", "s3.endpoint=http://s3"]
    sets.append("kafka.bootstrapServers=k:9092")
    command = [_helm(), "template", "rel", CHART_PATH]
    for item in sets:
        command += ["--set", item]
    done = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    )
    assert done.returncode != 0
    assert "secrets.values" in done.stderr
