from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

from server.repositories import PlatformRepository


@contextmanager
def sqlite_repository(path: Path) -> Iterator[PlatformRepository]:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    try:
        yield PlatformRepository(conn)
    finally:
        conn.close()


def database_url() -> str:
    return os.environ.get("HERMES_SAAS_DATABASE_URL", "")


def repository_from_url(url: str):
    parsed = urlparse(url)
    if parsed.scheme in ("postgres", "postgresql"):
        return _unimplemented_postgres_repository()
    if parsed.scheme == "sqlite":
        return sqlite_repository(Path(parsed.path))
    return sqlite_repository(Path(url))


@contextmanager
def _unimplemented_postgres_repository() -> Iterator[PlatformRepository]:
    raise RuntimeError("Postgres repository adapter is not implemented")
    yield
