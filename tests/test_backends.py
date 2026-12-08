from __future__ import annotations

import sqlite3

import pytest

from querydiff.backends import SQLiteDatabase, connect, describe, redact
from querydiff.errors import QuerydiffError


def make_db(path):
    conn = sqlite3.connect(str(path))
    conn.executescript(
        "CREATE TABLE t (id INTEGER, name TEXT, b BLOB, r REAL);"
        "INSERT INTO t VALUES (1, 'a', x'00ff', 1.5), (2, NULL, NULL, 2.0);"
    )
    conn.commit()
    conn.close()


def test_sqlite_path_and_url(tmp_path):
    path = tmp_path / "x.db"
    make_db(path)
    for target in (str(path), f"sqlite:///{path}"):
        with connect(target) as db:
            cols, rows = db.execute("SELECT * FROM t ORDER BY id")
            assert cols == ["id", "name", "b", "r"]
            assert rows == [[1, "a", b"\x00\xff", 1.5], [2, None, None, 2.0]]
            assert describe(db) == target


def test_sqlite_is_read_only(tmp_path):
    path = tmp_path / "x.db"
    make_db(path)
    with connect(str(path)) as db:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM t")


def test_sqlite_missing_file_is_not_created(tmp_path):
    with pytest.raises(QuerydiffError, match="not found"):
        connect(str(tmp_path / "nope.db"))
    assert not (tmp_path / "nope.db").exists()


def test_connect_rejects_empty():
    with pytest.raises(QuerydiffError):
        connect("  ")


def test_from_script_and_invalid_utf8():
    db = SQLiteDatabase.from_script(
        "CREATE TABLE t (v TEXT); INSERT INTO t VALUES (CAST(x'ff41' AS TEXT));"
    )
    cols, rows = db.execute("SELECT v FROM t")
    assert rows == [["\ufffdA"]]
    db.close()


def test_sqlalchemy_url(tmp_path):
    pytest.importorskip("sqlalchemy")
    path = tmp_path / "x.db"
    make_db(path)
    url = f"sqlite+pysqlite:///{path}"
    with connect(url) as db:
        assert db.kind == "sqlalchemy"
        cols, rows = db.execute("SELECT id, name, r FROM t ORDER BY id")
        assert cols == ["id", "name", "r"] and rows == [[1, "a", 1.5], [2, None, 2.0]]
        with pytest.raises(Exception):
            db.execute("SELECT * FROM missing")
        # still usable after an error
        assert db.execute("SELECT 1 AS one")[1] == [[1]]


def test_sqlalchemy_bad_url():
    pytest.importorskip("sqlalchemy")
    with pytest.raises(QuerydiffError, match="cannot connect"):
        connect("nosuchdialect://user:secret@host/db")


def test_duckdb(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "x.duckdb"
    conn = duckdb.connect(str(path))
    conn.execute(
        "CREATE TABLE t AS SELECT 1 AS id, 2.5::DECIMAL(5,2) AS amount, DATE '2026-01-02' AS d"
    )
    conn.close()
    for target in (str(path), f"duckdb:///{path}"):
        with connect(target) as db:
            cols, rows = db.execute("SELECT * FROM t")
            assert cols == ["id", "amount", "d"] and rows == [[1, 2.5, "2026-01-02"]]


def test_redact():
    assert redact("postgresql://user:secret@host:5432/db") == "postgresql://user:***@host:5432/db"
    assert redact("sqlite:///x.db") == "sqlite:///x.db"
