"""Engine factory. Keep one engine per role per process and reuse it."""

from sqlalchemy import Engine, create_engine


def make_engine(url: str) -> Engine:
    """Create an engine with pool pre-ping on (drops dead connections quietly)."""
    return create_engine(url, pool_pre_ping=True)
