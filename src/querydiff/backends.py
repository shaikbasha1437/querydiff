"""Open a database from a path or URL and run read-only queries on it.

* A file path, ``sqlite:///path`` or ``file:`` URI uses the standard-library ``sqlite3`` module and
  opens the file read-only, so a missing file is an error rather than a new empty database.
* ``duckdb:///path`` (or a path ending in ``.duckdb``) needs the ``duckdb`` extra.
* Any other URL (``postgresql://...``, ``mysql+pymysql://...``) is handed to SQLAlchemy, which
  needs the ``sqlalchemy`` extra plus the driver for that database.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from .errors import QuerydiffError
from .values import normalize

_PASSWORD_RE = re.compile(r"(://[^:/@]+):[^@/]*@")


def redact(url: str) -> str:
    """Hide a password in a URL before it is printed or written to a report."""
    return _PASSWORD_RE.sub(r"\1:***@", url)


class Database:
    """A connection that returns ``(columns, rows)`` with normalised values."""

    kind = "database"

    def __init__(self, label: str):
        self.label = label

    def execute(self, sql: str):  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - interface
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _rows(cursor_description, rows) -> tuple:
    columns = [d[0] for d in cursor_description or []]
    return columns, [[normalize(v) for v in row] for row in rows]


class SQLiteDatabase(Database):
    kind = "sqlite"

    def __init__(self, path: str, label: Optional[str] = None):
        super().__init__(label or path)
        file = Path(path)
        if not file.is_file():
            raise QuerydiffError(f"database file not found: {path}")
        uri = "file:" + quote(str(file.resolve())) + "?mode=ro"
        try:
            self._conn = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as exc:  # pragma: no cover - rare
            raise QuerydiffError(f"cannot open {path}: {exc}") from None
        self._conn.text_factory = _text

    @classmethod
    def from_script(cls, script: str, label: str = ":memory:") -> "SQLiteDatabase":
        """An in-memory database built by running ``script`` (handy in tests)."""
        db = cls.__new__(cls)
        Database.__init__(db, label)
        db._conn = sqlite3.connect(":memory:")
        db._conn.text_factory = _text
        db._conn.executescript(script)
        return db

    def execute(self, sql: str):
        cur = self._conn.execute(sql)
        try:
            return _rows(cur.description, cur.fetchall())
        finally:
            cur.close()

    def close(self) -> None:
        self._conn.close()


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


class DuckDBDatabase(Database):  # pragma: no cover - exercised only when duckdb is installed
    kind = "duckdb"

    def __init__(self, path: str, label: Optional[str] = None):
        super().__init__(label or path)
        try:
            import duckdb
        except ImportError:
            raise QuerydiffError(
                "DuckDB support needs the duckdb extra: pip install 'querydiff[duckdb]'"
            ) from None
        if not Path(path).is_file():
            raise QuerydiffError(f"database file not found: {path}")
        self._conn = duckdb.connect(path, read_only=True)

    def execute(self, sql: str):
        cur = self._conn.execute(sql)
        return _rows(cur.description, cur.fetchall())

    def close(self) -> None:
        self._conn.close()


class SQLAlchemyDatabase(Database):
    kind = "sqlalchemy"

    def __init__(self, url: str, label: Optional[str] = None):
        super().__init__(label or redact(url))
        try:
            import sqlalchemy
        except ImportError:
            raise QuerydiffError(
                "this URL needs SQLAlchemy: pip install 'querydiff[sqlalchemy]' plus the driver"
            ) from None
        self._sa = sqlalchemy
        try:
            self._engine = sqlalchemy.create_engine(url)
            self._conn = self._engine.connect()
        except Exception as exc:  # noqa: BLE001 - driver errors vary widely
            first = (str(exc).strip().splitlines() or [""])[0]
            raise QuerydiffError(
                f"cannot connect to {redact(url)}: {type(exc).__name__}: {redact(first)}"
            ) from None

    def execute(self, sql: str):
        try:
            result = self._conn.execute(self._sa.text(sql))
            columns = list(result.keys())
            rows = result.fetchall() if result.returns_rows else []
        finally:
            # never leave a transaction open between queries
            self._conn.rollback()
        return columns, [[normalize(v) for v in row] for row in rows]

    def close(self) -> None:
        self._conn.close()
        self._engine.dispose()


def connect(url: str, label: Optional[str] = None) -> Database:
    """Open ``url`` (a path or URL) and return a :class:`Database`."""
    if not isinstance(url, str) or not url.strip():
        raise QuerydiffError("a database path or URL is required")
    url = url.strip()
    lowered = url.lower()
    if lowered.startswith("sqlite:///"):
        path = url[len("sqlite:///") :]
        return SQLiteDatabase(path, label or url)
    if lowered.startswith("duckdb:///"):
        return DuckDBDatabase(url[len("duckdb:///") :], label or url)
    if "://" in url:
        return SQLAlchemyDatabase(url, label)
    if lowered.endswith(".duckdb"):
        return DuckDBDatabase(url, label)
    return SQLiteDatabase(url, label)


def describe(db: Any) -> str:
    return getattr(db, "label", str(db))
