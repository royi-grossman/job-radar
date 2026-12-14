"""The observability profile, its configuration files and the dashboard."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "compose.yaml"
OBS_DIR = ROOT / "deploy" / "observability"
DASHBOARD = OBS_DIR / "grafana" / "dashboards" / "job-radar-pipeline.json"
OBS_SERVICES = ("prometheus", "grafana", "jaeger")
EMITTING_SERVICES = (
    "worker-greenhouse",
    "worker-comeet",
    "worker-lever",
    "worker-control",
    "relay",
    "classifier",
)
MEMORY_UNITS = {"b": 1, "k": 1024, "m": 1024**2, "g": 1024**3}
# Metrics the instrumentation library records, not this code.
LIBRARY_METRICS = frozenset(
    f"http_server_request_duration_seconds{suffix}" for suffix in ("_bucket", "_sum", "_count")
)


def _services() -> dict[str, dict[str, Any]]:
    loaded = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services: dict[str, dict[str, Any]] = loaded["services"]
    return services


def _bytes(limit: str) -> int:
    match = re.fullmatch(r"(\d+)([bkmg])", str(limit).lower())
    assert match is not None, limit
    return int(match.group(1)) * MEMORY_UNITS[match.group(2)]


def test_the_profile_holds_exactly_the_three_services() -> None:
    services = _services()
    in_profile = {n for n, s in services.items() if "obs" in (s.get("profiles") or [])}

    assert in_profile == set(OBS_SERVICES)
    for name in OBS_SERVICES:
        assert services[name]["profiles"] == ["obs"]


def test_images_are_pinned_to_a_version() -> None:
    for name in OBS_SERVICES:
        image = _services()[name]["image"]
        tag = image.rpartition(":")[2]
        assert ":" in image and tag != "latest" and re.search(r"\d+\.\d+", tag), image


def test_every_port_is_bound_to_localhost() -> None:
    for name in OBS_SERVICES:
        ports = _services()[name].get("ports") or []
        assert ports, name
        for port in ports:
            assert str(port).startswith("127.0.0.1:"), f"{name}: {port}"


def test_memory_is_limited_to_about_a_gigabyte_together() -> None:
    limits = [_bytes(_services()[name]["mem_limit"]) for name in OBS_SERVICES]

    assert 0.8 * 1024**3 <= sum(limits) <= 1.2 * 1024**3


def test_every_service_has_a_health_check() -> None:
    for name in OBS_SERVICES:
        check = _services()[name]["healthcheck"]
        assert check["test"], name
        assert check["interval"] and check["retries"], name


def test_prometheus_takes_otlp_and_keeps_seven_days_in_a_volume() -> None:
    prometheus = _services()["prometheus"]
    command = [str(part) for part in prometheus["command"]]

    assert "--web.enable-otlp-receiver" in command
    assert "--storage.tsdb.retention.time=7d" in command
    data_path = next(c.split("=", 1)[1] for c in command if c.startswith("--storage.tsdb.path="))
    volumes = [str(v) for v in prometheus["volumes"]]
    named = [v for v in volumes if v.endswith(f":{data_path}")]
    assert len(named) == 1
    volume = named[0].split(":", 1)[0]
    assert not volume.startswith((".", "/")), "the data is in a named volume"
    assert volume in yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["volumes"]


def test_grafana_is_a_read_only_viewer_that_does_not_phone_home() -> None:
    env = {str(k): str(v) for k, v in _services()["grafana"]["environment"].items()}

    assert env["GF_AUTH_ANONYMOUS_ENABLED"] == "true"
    assert env["GF_AUTH_ANONYMOUS_ORG_ROLE"] == "Viewer"
    assert env["GF_ANALYTICS_REPORTING_ENABLED"] == "false"
    assert env["GF_ANALYTICS_CHECK_FOR_UPDATES"] == "false"
    assert env["GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES"] == "false"
    assert env["GF_USERS_DEFAULT_THEME"] == "dark"


def test_grafana_gets_its_datasources_and_dashboard_from_files() -> None:
    volumes = [str(v) for v in _services()["grafana"]["volumes"]]

    assert any(v.endswith(":/etc/grafana/provisioning/datasources:ro") for v in volumes)
    assert any(v.endswith(":/etc/grafana/provisioning/dashboards:ro") for v in volumes)
    assert any(v.endswith(":/var/lib/grafana/dashboards:ro") for v in volumes)
    sources = yaml.safe_load(
        (OBS_DIR / "grafana" / "provisioning" / "datasources" / "datasources.yml").read_text(
            encoding="utf-8"
        )
    )["datasources"]
    assert {(s["type"], s["uid"]) for s in sources} == {
        ("prometheus", "prometheus"),
        ("jaeger", "jaeger"),
    }


def test_the_services_that_emit_get_endpoints_by_container_name() -> None:
    for name in EMITTING_SERVICES:
        env = _services()[name]["environment"]
        assert env["RADAR_OTLP_TRACES_ENDPOINT"] == "http://jaeger:4318/v1/traces", name
        assert (
            env["RADAR_OTLP_METRICS_ENDPOINT"] == "http://prometheus:9090/api/v1/otlp/v1/metrics"
        ), name


def test_the_scheduler_services_do_not_wait_for_the_profile() -> None:
    for name in EMITTING_SERVICES:
        depends_on = _services()[name]["depends_on"]
        assert not set(depends_on) & set(OBS_SERVICES), name


def test_jaeger_ports_include_the_otlp_http_receiver() -> None:
    ports = [str(p) for p in _services()["jaeger"]["ports"]]

    assert "127.0.0.1:4318:4318" in ports
    assert "127.0.0.1:16686:16686" in ports


@pytest.mark.skipif(shutil.which("docker") is None, reason="the docker command is not installed")
def test_compose_accepts_the_file_with_every_profile(tmp_path: Path) -> None:
    # The services name .env relative to the project folder. A copy of the example stands in
    # for it, so the test needs no local settings and never reads real ones.
    shutil.copy(ROOT / ".env.example", tmp_path / ".env")
    done = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(tmp_path / ".env"),
            "--project-directory",
            str(tmp_path),
            "-f",
            str(COMPOSE),
            "--profile",
            "obs",
            "--profile",
            "scheduler",
            "config",
            "--quiet",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr


def test_make_targets_start_and_stop_the_profile() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

    assert re.search(r"^obs-up:\n\t.*--profile obs up -d --wait", makefile, re.MULTILINE)
    assert re.search(r"^obs-down:\n\t.*--profile obs (stop|down)", makefile, re.MULTILINE)
    down = re.search(r"^down:\n((?:\t.*\n)+)", makefile, re.MULTILINE)
    assert down is not None and "--profile obs" in down.group(1)


# ---------------------------------------------------------------- the dashboard


def _dashboard() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    return loaded


def _prometheus_names_in_code() -> set[str]:
    """The Prometheus names of the instruments in ``obs/_otel.py``.

    Dots become underscores; a counter gets ``_total`` and a unit of seconds gets ``_seconds``;
    a histogram is read as its ``_bucket``, ``_sum`` and ``_count`` series.
    """
    source = (ROOT / "src" / "job_radar" / "obs" / "_otel.py").read_text(encoding="utf-8")
    pattern = re.compile(
        r"create_(counter|histogram|observable_gauge)\(\s*\"([a-z.]+)\"(?:.|\n)*?unit=\"([^\"]*)\""
    )
    names: set[str] = set()
    for kind, name, unit in pattern.findall(source):
        base = name.replace(".", "_") + ("_seconds" if unit == "s" else "")
        if kind == "counter":
            names.add(base + "_total")
        elif kind == "histogram":
            names |= {base + "_bucket", base + "_sum", base + "_count"}
        else:
            names.add(base)
    return names


def _expressions(dashboard: dict[str, Any]) -> list[str]:
    return [t["expr"] for p in dashboard["panels"] for t in p.get("targets", [])]


def test_the_dashboard_is_one_dark_dashboard_with_the_agreed_defaults() -> None:
    dashboard = _dashboard()

    assert dashboard["title"] == "Job Radar pipeline"
    assert dashboard["style"] == "dark"
    assert dashboard["refresh"] == "5s"
    assert dashboard["time"] == {"from": "now-30m", "to": "now"}


def test_every_panel_has_a_title_and_a_place_that_fits_the_screen() -> None:
    panels = _dashboard()["panels"]

    assert len(panels) == 11
    for panel in panels:
        assert panel["title"].strip()
        position = panel["gridPos"]
        assert position["x"] + position["w"] <= 24
    assert max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in panels) <= 18  # one screen


def test_every_metric_the_dashboard_uses_exists() -> None:
    known = _prometheus_names_in_code() | LIBRARY_METRICS
    used = {
        name
        for expression in _expressions(_dashboard())
        for name in re.findall(r"\b((?:radar|http_server)_[a-z_]+)", expression)
    }

    assert used
    assert used <= known, sorted(used - known)


def test_every_instrument_in_the_code_is_found_by_the_scan() -> None:
    names = _prometheus_names_in_code()

    assert {
        "radar_polls_total",
        "radar_poll_duration_seconds_bucket",
        "radar_postings_total",
        "radar_events_published_total",
        "radar_events_handled_total",
        "radar_classify_duration_seconds_bucket",
        "radar_verdicts_total",
        "radar_consumer_lag",
        "radar_outbox_backlog",
        "radar_boards",
    } <= names


def test_the_library_metric_name_is_the_one_the_installed_instrumentation_records() -> None:
    from opentelemetry.semconv.metrics.http_metrics import (
        HTTP_SERVER_REQUEST_DURATION,
    )

    assert HTTP_SERVER_REQUEST_DURATION.replace(".", "_") + "_seconds_bucket" in LIBRARY_METRICS


def test_the_dashboard_queries_use_the_provisioned_datasource_and_label_names() -> None:
    for panel in _dashboard()["panels"]:
        for target in panel.get("targets", []):
            assert target["datasource"] == {"type": "prometheus", "uid": "prometheus"}
    joined = " ".join(_expressions(_dashboard()))
    for label in ("hiring_system", "outcome", "status", "value", "http_route"):
        assert label in joined


def test_the_dashboard_links_to_the_traces() -> None:
    dashboard = _dashboard()
    urls = [link["url"] for link in dashboard["links"]]
    text = [p["options"]["content"] for p in dashboard["panels"] if p["type"] == "text"]

    assert any("16686" in url for url in urls)
    assert any("16686" in content for content in text)
