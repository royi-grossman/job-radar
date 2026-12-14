"""A migrated database, seeded as the owner, and the MCP server on the app_core role."""

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import sessionmaker

from job_radar.mcp.server import create_server, make_read_only_engine
from tests.api.support import Seed
from tests.conftest import MigratedDb

NOW = datetime(2026, 1, 12, 10, 0, tzinfo=UTC)  # 12:00 in Israel (winter, UTC+2)


@dataclass(slots=True)
class Mcp:
    db: MigratedDb
    seed: Seed
    server: MCPServer
    user_id: int

    def call(self, tool: str, **arguments: Any) -> tuple[bool, Any]:
        """Call a tool through an in-memory client: (is_error, structured content or text)."""

        async def go() -> tuple[bool, Any]:
            async with Client(self.server) as client:
                result = await client.call_tool(tool, arguments)
                if result.structured_content is not None:
                    return result.is_error, result.structured_content
                return result.is_error, " ".join(getattr(c, "text", "") for c in result.content)

        return asyncio.run(go())

    def ok(self, tool: str, **arguments: Any) -> Any:
        is_error, content = self.call(tool, **arguments)
        assert not is_error, content
        return content


@pytest.fixture
def mcp_env(migrated_db: MigratedDb) -> Iterator[Mcp]:
    seed = Seed(migrated_db.owner)
    url = migrated_db.core.url.render_as_string(hide_password=False)
    engine = make_read_only_engine(url)
    user_id = seed.owner_user()
    server = create_server(sessionmaker(engine, expire_on_commit=False), user_id, lambda: NOW)
    try:
        yield Mcp(migrated_db, seed, server, user_id)
    finally:
        engine.dispose()


Factory = Callable[..., int]
