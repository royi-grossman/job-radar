"""Serving the built web app: its hashed files, and ``index.html`` for every other page path."""

import logging
from pathlib import Path
from typing import Final

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.convertors import StringConvertor, register_url_convertor

__all__ = ["mount_web"]

log = logging.getLogger(__name__)

_IMMUTABLE: Final = "public, max-age=31536000, immutable"
_NO_CACHE: Final = "no-cache"
# Spelled out because the system's table can be wrong (Windows may call scripts plain text).
_MEDIA_TYPES: Final = {
    ".css": "text/css",
    ".html": "text/html",
    ".js": "text/javascript",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}


class _WebPathConvertor(StringConvertor):
    """Any path except ``api`` and what is under it, so the API's own 404 and 405 stay."""

    regex = "(?!api(?:/|$)).*"


register_url_convertor("webpath", _WebPathConvertor())


def _file_inside(root: Path, path: str) -> Path | None:
    """The file ``path`` names inside ``root``; None when it names none."""
    # Refused before the disk is touched: on Windows a backslash or a colon can name another
    # drive or a network share.
    if "\\" in path or ":" in path or path.startswith("/") or ".." in path.split("/"):
        return None
    try:
        found = (root / path).resolve()
        if found.is_relative_to(root) and found.is_file():
            return found
    except (OSError, ValueError):  # a name the file system cannot hold
        return None
    return None


def mount_web(app: FastAPI, web_dist: Path | None) -> None:
    """Serve ``web_dist`` when it holds an ``index.html``. Call after the API routes."""
    if web_dist is None or not (web_dist / "index.html").is_file():
        log.info("web app not served: no index.html in %s", web_dist)
        return
    root = web_dist.resolve()
    index = root / "index.html"
    assets = root / "assets"

    def web_file(path: str) -> FileResponse:
        found = _file_inside(root, path)
        headers: dict[str, str] = {}
        if found is None:
            # A missing build file is an error; any other path is a page of the app.
            if path.startswith("assets/"):
                raise HTTPException(status_code=404)
            found = index
        elif found.is_relative_to(assets):
            headers["Cache-Control"] = _IMMUTABLE
        if found == index:
            headers["Cache-Control"] = _NO_CACHE
        return FileResponse(found, headers=headers, media_type=_MEDIA_TYPES.get(found.suffix))

    app.add_api_route("/{path:webpath}", web_file, methods=["GET", "HEAD"], include_in_schema=False)
    log.info("serving the web app from %s", root)
