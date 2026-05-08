from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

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
