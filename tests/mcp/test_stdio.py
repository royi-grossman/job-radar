"""The real command over real stdio: stdout carries nothing but protocol messages."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration


def test_stdio_server_speaks_only_protocol_on_stdout(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    env = {
        **os.environ,
        "RADAR_DB_CORE_URL": migrated_db.core.url.render_as_string(hide_password=False),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "job_radar", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=tmp_path,  # no .env file here
        env=env,
    )
    watchdog = threading.Timer(90, proc.kill)
    watchdog.start()
    seen: list[str] = []
    assert proc.stdin is not None
    assert proc.stdout is not None

    def send(message: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def answer(request_id: int) -> dict[str, Any]:
        assert proc.stdout is not None
        while True:
            line = proc.stdout.readline()
            assert line, "the server closed stdout"
            seen.append(line)
            message = json.loads(line)  # a non-protocol line fails here
            assert message["jsonrpc"] == "2.0"
            if message.get("id") == request_id:
                return message  # type: ignore[no-any-return]

    try:
        send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            }
        )
        assert "result" in answer(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = sorted(t["name"] for t in answer(2)["result"]["tools"])
        assert names == ["get_company", "search_postings", "source_health"]
        send(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "source_health", "arguments": {}},
            }
        )
        result = answer(3)["result"]
        assert not result.get("isError")
        assert len(result["structuredContent"]["systems"]) == 3
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        watchdog.cancel()
        remaining = proc.stdout.read()
        proc.stdout.close()
        assert proc.stderr is not None
        proc.stderr.close()
    for line in [*seen, *remaining.splitlines()]:
        assert json.loads(line)["jsonrpc"] == "2.0"
