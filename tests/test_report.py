from __future__ import annotations

import json
import xml.etree.ElementTree as ET

from querydiff.backends import SQLiteDatabase
from querydiff.report import (
    detail_lines,
    headline,
    render_html,
    render_json,
    render_junit,
    render_markdown,
    render_text,
)
from querydiff.runner import run_suite
from querydiff.suite import suite_from_dict


def report_for(queries, base, cand):
    suite = suite_from_dict({"name": "t<&>", "queries": queries})
    b = SQLiteDatabase.from_script(base, "base")
    c = SQLiteDatabase.from_script(cand, "cand")
    with b, c:
        return run_suite(suite, b, c)


BASE = "CREATE TABLE t (id INTEGER, v REAL, s TEXT); INSERT INTO t VALUES (1, 1.0, 'a'), (2, 2.0, 'b'), (3, 3.0, 'c');"
CAND = "CREATE TABLE t (id INTEGER, v REAL, s TEXT, extra INTEGER); INSERT INTO t VALUES (1, 1.0, 'a|x', 0), (2, 2.5, 'b', 0), (4, 4.0, 'd', 0);"


def full_report():
    return report_for(
        [
            {"name": "keyed", "sql": "SELECT * FROM t", "key": "id", "max_examples": 1},
            {"name": "ordered", "sql": "SELECT id FROM t ORDER BY id", "ordered": True},
            {"name": "unordered", "sql": "SELECT id FROM t"},
            {"name": "same", "sql": "SELECT 1 AS x"},
            {"name": "err", "sql": "SELECT * FROM nope", "description": "broken <on purpose>"},
            {
                "name": "allowed",
                "sql": "SELECT * FROM t",
                "key": "id",
                "allow": ["schema", "added_rows", "removed_rows", "changed_values"],
            },
            {
                "name": "tol",
                "sql": "SELECT id, v FROM t WHERE id = 2",
                "key": "id",
                "tolerance": 0.6,
            },
        ],
        BASE,
        CAND,
    )


def test_headlines():
    named = {r["name"]: r for r in full_report()["queries"]}
    assert headline(named["keyed"]) == (
        "3 rows; columns added: extra; 1 added; 1 removed; 2 changed (v, s)"
    )
    assert headline(named["err"]) == "both queries failed: no such table: nope"
    assert headline(named["same"]) == "1 row"
    assert headline(named["tol"]) == "1 row; 1 cell within tolerance (max delta 0.5)"
    assert "allowed: schema, added_rows, removed_rows, changed_values" in headline(named["allowed"])
    assert named["allowed"]["status"] == "pass"
    lines = detail_lines(named["keyed"])
    assert "  ... and 1 more" in lines
    assert any(line.startswith("  - id=2: v 2 -> 2.5 (+0.5)") for line in lines) or any(
        "s 'a' -> 'a|x'" in line for line in lines
    )
    assert detail_lines(named["err"]) == []
    ordered = detail_lines(named["ordered"])
    assert ordered == ["changed rows (1)", "  - row 3: id 3 -> 4 (+1)"]


def test_text_report():
    text = render_text(full_report())
    assert text.startswith("querydiff 0.1.0  suite: t<&>\nbaseline:  base\ncandidate: cand\n")
    assert "ERROR  err" in text and "PASS   same" in text
    assert text.rstrip().endswith("ERROR: 7 queries, 3 passed, 3 failed, 1 error")
    short = render_text(full_report(), details=False)
    assert "changed rows" not in short


def test_markdown_report():
    md = render_markdown(full_report())
    assert md.startswith("# querydiff report: t<&>")
    assert "| FAIL | keyed | key id |" in md and "s 'a' -> 'a|x'" in md
    assert "## ERROR: err" in md and "broken <on purpose>" in md
    assert "```text" in md


def test_junit_report_is_valid_xml():
    xml = render_junit(full_report())
    root = ET.fromstring(xml.encode())
    assert (
        root.tag == "testsuites" and root.attrib["failures"] == "3" and root.attrib["errors"] == "1"
    )
    cases = root.findall("./testsuite/testcase")
    assert len(cases) == 7
    failure = cases[0].find("failure")
    assert failure is not None and "columns added: extra" in failure.attrib["message"]
    assert cases[4].find("error").attrib["type"] == "query_error"
    assert cases[3].find("failure") is None and cases[3].attrib["classname"] == "querydiff.t<&>"


def test_html_and_json_reports():
    report = full_report()
    html = render_html(report)
    assert html.startswith("<!doctype html>") and "t&lt;&amp;&gt;" in html
    assert "broken &lt;on purpose&gt;" in html and "<script" not in html
    data = json.loads(render_json(report))
    assert data == json.loads(json.dumps(report))
    assert data["tool"] == "querydiff"


def test_singular_summary():
    report = report_for([{"name": "a", "sql": "SELECT 1"}], BASE, BASE)
    assert render_text(report).rstrip().endswith("PASS: 1 query, 1 passed, 0 failed, 0 errors")
