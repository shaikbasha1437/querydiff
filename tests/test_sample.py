"""The bundled sample must find exactly the planted regressions, and nothing else."""

from __future__ import annotations

import sqlite3

import pytest

from querydiff.backends import connect
from querydiff.compare import compare_results
from querydiff.runner import run_suite
from querydiff.sample import database_sql, raw_rows, write_sample
from querydiff.suite import load_suite


@pytest.fixture()
def report(sample_dir):
    suite = load_suite(sample_dir / "suite.yaml")
    with connect(suite.baseline) as b, connect(suite.candidate) as c:
        return run_suite(suite, b, c)


def by_name(report):
    return {r["name"]: r for r in report["queries"]}


def test_summary(report):
    assert report["summary"] == {
        "queries": 8,
        "passed": 2,
        "failed": 6,
        "errors": 0,
        "status": "fail",
    }


def test_regression_1_inner_join_drops_orphan_orders(report):
    r = by_name(report)["fct_orders"]
    assert r["failures"] == ["row_count", "removed_rows"]
    assert r["row_count"] == {"baseline": 50, "candidate": 48, "delta": -2}
    assert [e["key"] for e in r["examples"]["removed"]] == [[1017], [1038]]


def test_regression_2_cancelled_orders_counted(report):
    r = by_name(report)["revenue_monthly"]
    assert r["failures"] == ["changed_values"]
    assert r["rows"]["changed"] == 5
    assert [c["column"] for c in r["changed_columns"]] == ["orders", "revenue"]


def test_regression_3_null_region(report):
    r = by_name(report)["dim_customers"]
    assert r["failures"] == ["changed_values"]
    assert [e["key"] for e in r["examples"]["changed"]] == [[4], [9]]


def test_regression_4_renamed_column(report):
    r = by_name(report)["dim_products"]
    assert r["failures"] == ["schema"]
    assert r["schema"]["removed"] == ["category"] and r["schema"]["added"] == ["category_name"]


def test_regression_5_overlapping_ranges_duplicate_lines(report):
    r = by_name(report)["fct_order_lines"]
    assert r["failures"] == ["row_count", "added_rows"]
    assert r["duplicate_keys"] == {"baseline": 0, "candidate": 1}
    assert all(e["key"][0] == 1030 for e in r["examples"]["added"])
    lines_1030 = sum(1 for item in raw_rows()["order_items"] if item[0] == 1030)
    assert r["rows"]["added"] == lines_1030


def test_row_counts_query_points_at_the_two_models(report):
    r = by_name(report)["model_row_counts"]
    assert [e["key"] for e in r["examples"]["changed"]] == [["fct_orders"], ["fct_order_lines"]]


def test_harmless_changes_pass(report):
    named = by_name(report)
    assert named["rpt_product_catalog"]["status"] == "pass"
    cat = named["revenue_by_category"]
    assert cat["status"] == "pass"
    assert cat["tolerated"]["cells"] >= 1 and cat["tolerated"]["max_abs_delta"] < 1e-9


def test_float_noise_is_caught_without_tolerance(sample_dir):
    b, c = connect(str(sample_dir / "baseline.db")), connect(str(sample_dir / "candidate.db"))
    with b, c:
        sql = "SELECT * FROM revenue_by_category"
        res = compare_results(b.execute(sql), c.execute(sql), key=["category"])
    assert res["status"] == "fail" and res["failures"] == ["changed_values"]


def test_catalog_order_really_differs(sample_dir):
    b, c = connect(str(sample_dir / "baseline.db")), connect(str(sample_dir / "candidate.db"))
    with b, c:
        sql = "SELECT * FROM rpt_product_catalog"
        assert b.execute(sql)[1] != c.execute(sql)[1]
        res = compare_results(b.execute(sql), c.execute(sql), ordered=True)
    assert res["status"] == "fail"


def test_raw_tables_are_identical(sample_dir):
    for table in ("customers", "products", "orders", "order_items"):
        rows = []
        for name in ("baseline.db", "candidate.db"):
            conn = sqlite3.connect(str(sample_dir / name))
            rows.append(conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall())
            conn.close()
        assert rows[0] == rows[1]


def test_write_sample_refuses_to_overwrite(sample_dir):
    with pytest.raises(FileExistsError, match="--force"):
        write_sample(sample_dir)
    write_sample(sample_dir, force=True)


def test_database_sql_side():
    with pytest.raises(ValueError):
        database_sql("other")
    assert "INNER" not in database_sql("baseline")
