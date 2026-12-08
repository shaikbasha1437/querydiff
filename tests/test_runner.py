from __future__ import annotations

from querydiff.backends import SQLiteDatabase
from querydiff.runner import compare_query, run_suite
from querydiff.suite import suite_from_dict

BASE = "CREATE TABLE t (id INTEGER, v REAL); INSERT INTO t VALUES (1, 1.0), (2, 2.0);"


def dbs(candidate_extra=""):
    return (
        SQLiteDatabase.from_script(BASE, "base"),
        SQLiteDatabase.from_script(BASE + candidate_extra, "cand"),
    )


def test_run_suite_statuses_and_summary():
    suite = suite_from_dict(
        {
            "name": "s",
            "queries": [
                {"name": "same", "sql": "SELECT * FROM t", "key": "id"},
                {"name": "diff", "sql": "SELECT * FROM t", "key": "id"},
                {
                    "name": "broken",
                    "baseline_sql": "SELECT * FROM t",
                    "candidate_sql": "SELECT * FROM nope",
                },
                {"name": "both", "sql": "SELECT * FROM nope"},
                {"name": "nokey", "sql": "SELECT v FROM t", "key": "id"},
            ],
        }
    )
    b, c = dbs("UPDATE t SET v = 5 WHERE id = 2;")
    seen = []
    with b, c:
        report = run_suite(suite, b, c, only=None, progress=seen.append)
    statuses = {r["name"]: r["status"] for r in report["queries"]}
    # "same" also sees the update, since both queries read the same table
    assert statuses == {
        "same": "fail",
        "diff": "fail",
        "broken": "error",
        "both": "error",
        "nokey": "error",
    }
    errs = {r["name"]: r["error"] for r in report["queries"] if r["status"] == "error"}
    assert errs["broken"] == {"side": "candidate", "message": "no such table: nope"}
    assert errs["both"]["side"] == "both"
    assert errs["nokey"] == {
        "side": "baseline",
        "message": "key column 'id' is not in the baseline result",
    }
    assert report["summary"] == {
        "queries": 5,
        "passed": 0,
        "failed": 2,
        "errors": 3,
        "status": "error",
    }
    assert report["baseline"] == "base" and report["candidate"] == "cand"
    assert len(seen) == 5


def test_only_and_labels():
    suite = suite_from_dict(
        {"queries": [{"name": "a", "sql": "SELECT 1"}, {"name": "b", "sql": "SELECT 2"}]}
    )
    b, c = dbs()
    with b, c:
        report = run_suite(suite, b, c, only=["b"], baseline_label="B", candidate_label="C")
    assert [r["name"] for r in report["queries"]] == ["b"]
    assert report["summary"]["status"] == "pass" and report["baseline"] == "B"


def test_compare_query_error_without_message():
    suite = suite_from_dict({"queries": [{"name": "a", "sql": "SELECT 1"}]})
    res = compare_query(suite.queries[0], ValueError(""), (["x"], [[1]]))
    assert res["error"] == {"side": "baseline", "message": "ValueError"}
