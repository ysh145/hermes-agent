from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

from server.repositories import PlatformRepository
from server.repositories_postgres import PostgresRepository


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
        return postgres_repository(url)
    if parsed.scheme == "sqlite":
        return sqlite_repository(Path(parsed.path))
    return sqlite_repository(Path(url))


@contextmanager
def postgres_repository(url: str) -> Iterator[PostgresRepository]:
    conn = _connect_postgres(url)
    try:
        yield PostgresRepository(conn)
    finally:
        conn.close()


def _connect_postgres(url: str):
    try:
        import psycopg
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Postgres repository requires psycopg. Install the web extra: pip install -e '.[web]'"
        ) from exc
    return psycopg.connect(url)
