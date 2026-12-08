"""Request-scoped dependencies."""
from __future__ import annotations

import sqlite3
from typing import Iterator

from fastapi import Request

from colruyt_intel.db.schema import connect


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    # one connection per request; FastAPI may run the endpoint on another thread than this dependency
    conn = connect(request.app.state.settings.db_file, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()
