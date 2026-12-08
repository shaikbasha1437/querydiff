"""The browser demo must produce exactly what the Python package produces."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
import shutil
import subprocess

import pytest
import yaml

from conftest import ROOT
from querydiff import __version__
from querydiff.backends import SQLiteDatabase
from querydiff.errors import SuiteError
from querydiff.report import _CSS, render_html, render_junit, render_markdown, render_text
from querydiff.runner import run_suite
from querydiff.sample import SUITE_YAML, database_sql
from querydiff.suite import suite_from_dict
from querydiff.values import delta, format_value

DOCS = ROOT / "docs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

EDGE_BASE = """
CREATE TABLE t (id INTEGER, label TEXT, amount REAL, flag INTEGER, data BLOB, note TEXT);
INSERT INTO t VALUES
 (1, 'plain', 10.25, 1, x'00ff', 'n1'),
 (2, 'it''s <b>&"q"</b> | pipe', 0.1, 0, NULL, 'n2'),
 (3, NULL, 1e-7, NULL, x'01', 'n3'),
 (4, 'caf\u00e9 \u2603', 1e20, 1, NULL, 'n4'),
 (5, 'neg', -0.0, 2, NULL, 'n5'),
 (6, 'dup', 3.0, 3, NULL, 'n6'),
 (7, 'gone', 7.5, 1, NULL, 'n7');
CREATE TABLE seq (v INTEGER);
INSERT INTO seq VALUES (1), (2), (3), (4);
"""

EDGE_CAND = """
CREATE TABLE t (id INTEGER, label TEXT, amount REAL, flag TEXT, data BLOB, note TEXT);
INSERT INTO t VALUES
 (1, 'plain', 10.2501, '1', x'00fe', 'changed'),
 (2, 'it''s <b>&"q"</b> | pipe', 0.30000000000000004, '0', NULL, 'n2'),
 (3, 'now set', 2e-7, NULL, x'01', 'n3'),
 (4, 'caf\u00e9 \u2603', 1.0000001e20, '1', NULL, 'n4'),
 (5, 'neg', 0.0, '2', NULL, 'n5'),
 (6, 'dup', 3.0, '3', NULL, 'n6'),
 (6, 'dup', 3.0, '3', NULL, 'n6'),
 (8, 'new', 8.0, '1', NULL, 'n8');
CREATE TABLE seq (v INTEGER);
INSERT INTO seq VALUES (1), (3), (2), (5), (6);
"""

EDGE_SUITE = {
    "name": "edge cases & <xml>",
    "defaults": {"max_examples": 4},
    "queries": [
        {"name": "keyed", "sql": "SELECT * FROM t", "key": "id", "description": "Every column."},
        {
            "name": "ignore_note",
            "sql": "SELECT * FROM t",
            "key": ["ID"],
            "ignore": ["note", "flag"],
            "tolerance": {"amount": 0.001},
        },
        {
            "name": "relative",
            "sql": "SELECT id, amount FROM t",
            "key": "id",
            "rel_tolerance": 1e-6,
            "max_examples": 0,
        },
        {"name": "unordered", "sql": "SELECT v FROM seq"},
        {"name": "unordered_tol", "sql": "SELECT v * 1.0 AS v FROM seq", "tolerance": 1.5},
        {"name": "ordered", "sql": "SELECT v FROM seq", "ordered": True},
        {"name": "dup_columns", "sql": "SELECT id, label, label, id AS id FROM t", "key": "id"},
        {
            "name": "allowed",
            "sql": "SELECT * FROM t",
            "key": "id",
            "allow": "schema,row_count,added_rows,removed_rows,changed_values",
        },
        {
            "name": "missing_table",
            "baseline_sql": "SELECT * FROM seq",
            "candidate_sql": "SELECT * FROM nope",
        },
        {"name": "both_missing", "sql": "SELECT * FROM nope"},
        {"name": "missing_key", "sql": "SELECT label FROM t", "key": "id"},
        {"name": "empty", "sql": "SELECT * FROM t WHERE id > 100", "key": "id"},
        {
            "name": "renamed",
            "baseline_sql": "SELECT id, amount AS a FROM t",
            "candidate_sql": "SELECT amount AS b, id FROM t",
            "key": "id",
        },
    ],
}

SUITE_CASES = [
    EDGE_SUITE,
    {"queries": [{"name": "x", "sql": "S", "tolerance": "1e-3", "key": "a, b"}]},
    {"defaults": {"key": "id"}, "queries": [{"name": "o", "sql": "S", "ordered": True}]},
    [],
    {"queries": []},
    {"queries": [1]},
    {"queries": [{"name": "bad name", "sql": "x"}]},
    {"queries": [{"name": "a", "sql": "x"}, {"name": "a", "sql": "y"}]},
    {"queries": [{"name": "a", "sql": "x", "colour": 1}]},
    {"queries": [{"name": "a"}]},
    {"queries": [{"name": "a", "sql": "x", "file": "y"}]},
    {"queries": [{"name": "a", "file": "y.sql"}]},
    {"bogus": 1, "queries": []},
    {"defaults": [], "queries": []},
    {"defaults": {"sql": 1}, "queries": []},
    {"queries": [{"name": "a", "sql": "x", "allow": ["everything"]}]},
    {"queries": [{"name": "a", "sql": "x", "ordered": "yes"}]},
    {"queries": [{"name": "a", "sql": "x", "tolerance": -1}]},
    {"queries": [{"name": "a", "sql": "x", "tolerance": {"c": "x"}}]},
    {"queries": [{"name": "a", "sql": "x", "max_examples": -2}]},
    {"queries": [{"name": "a", "sql": "x", "key": "id", "ordered": True}]},
    {"queries": [{"name": "a", "sql": "x", "key": [""]}]},
    {"queries": [{"name": "it's", "sql": "x"}]},
    {"queries": [{"name": "a", "sql": "x", "description": 5}]},
    {"name": None, "queries": [{"name": "a", "sql": "x"}]},
    {"candidate": "", "queries": [{"name": "a", "sql": "x"}]},
]

VALUE_PAIRS = [
    [1046.51, 1226.31], [0.1, 0.30000000000000004], [1e-7, 2e-7], [1e20, 1.0000001e20],
    [10.25, 10.2501], [3, 3.0], [-1.5, 2.25], [123456.789, 0.001], [1e15, 2.5e15], [0.0001, 0.00012],
]  # fmt: skip


def big_ints_as_floats(value):
    """JSON from JS writes 1e20 as 100000000000000000000; read such integers back as floats."""
    if isinstance(value, dict):
        return {k: big_ints_as_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [big_ints_as_floats(v) for v in value]
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) >= 2**53:
        return float(value)
    return value


def run_node(job: dict, tmp_path):
    path = tmp_path / "job.json"
    path.write_text(json.dumps(job))
    proc = subprocess.run(
        [NODE, str(ROOT / "tests" / "parity_driver.js"), str(path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def py_case(baseline_script, candidate_script, suite_data, labels, overrides=None):
    suite = suite_from_dict(suite_data, overrides=overrides)
    b = SQLiteDatabase.from_script(baseline_script, labels["baseline"])
    c = SQLiteDatabase.from_script(candidate_script, labels["candidate"])
    with b, c:
        return run_suite(suite, b, c)


CASES = [
    (database_sql("baseline"), database_sql("candidate"), yaml.safe_load(SUITE_YAML),
     {"baseline": "baseline.db", "candidate": "candidate.db"}, None),
    (database_sql("baseline"), database_sql("candidate"), yaml.safe_load(SUITE_YAML),
     {"baseline": "b", "candidate": "c"}, {"max_examples": 1}),
    (EDGE_BASE, EDGE_CAND, EDGE_SUITE, {"baseline": "edge-a", "candidate": "edge-b"}, None),
    (EDGE_CAND, EDGE_BASE, EDGE_SUITE, {"baseline": "edge-b", "candidate": "edge-a"}, None),
]  # fmt: skip


@needs_node
def test_reports_match_python(tmp_path):
    job = {
        "cases": [
            {"baseline_script": b, "candidate_script": c, "suite": s, "labels": lab, "overrides": o}
            for b, c, s, lab, o in CASES
        ]
    }
    got = run_node(job, tmp_path)
    assert got["version"] == __version__
    for (b, c, s, lab, o), js in zip(CASES, got["cases"]):
        assert "error" not in js, js.get("error")
        py = py_case(b, c, s, lab, o)
        assert big_ints_as_floats(js["report"]) == json.loads(json.dumps(py))
        assert js["text"] == render_text(py)
        assert js["summary_text"] == render_text(py, details=False)
        assert js["markdown"] == render_markdown(py)
        assert js["junit"] == render_junit(py)
        assert js["html"] == render_html(py)


@needs_node
def test_edge_case_report_exercises_every_feature():
    py = py_case(EDGE_BASE, EDGE_CAND, EDGE_SUITE, {"baseline": "a", "candidate": "b"})
    named = {r["name"]: r for r in py["queries"]}
    assert named["keyed"]["schema"]["type_changes"] == [
        {"column": "flag", "baseline": "number", "candidate": "text"}
    ]
    assert named["ignore_note"]["tolerated"]["cells"] >= 1
    assert named["unordered_tol"]["tolerated"]["cells"] >= 1
    assert named["ordered"]["rows"]["changed"] >= 1
    assert named["dup_columns"]["columns"]["baseline"] == ["id", "label", "label:2", "id:2"]
    assert named["allowed"]["status"] == "pass"
    assert {named[n]["status"] for n in ("missing_table", "both_missing", "missing_key")} == {
        "error"
    }
    assert named["renamed"]["schema"]["order_changed"] is False
    assert named["empty"]["status"] == "pass"


@needs_node
def test_suite_validation_matches_python(tmp_path):
    got = run_node({"suites": SUITE_CASES}, tmp_path)
    for data, js in zip(SUITE_CASES, got["suites"]):
        try:
            suite = suite_from_dict(data)
        except SuiteError as exc:
            assert js == {"error": str(exc)}, data
            continue
        assert "ok" in js, js
        assert js["ok"] == [json.loads(json.dumps(dataclasses.asdict(q))) for q in suite.queries]


@needs_node
def test_yaml_and_value_formatting_match_python(tmp_path):
    got = run_node({"yaml": [SUITE_YAML], "values": VALUE_PAIRS}, tmp_path)
    assert got["yaml"] == [yaml.safe_load(SUITE_YAML)]
    for pair, js in zip(VALUE_PAIRS, got["values"]):
        assert js["fmt"] == [format_value(v) for v in pair]
        assert js["delta"] == delta(*pair)
        assert js["fmt_delta"] == format_value(delta(*pair))


def test_data_js_is_fresh():
    spec = importlib.util.spec_from_file_location(
        "build_samples", ROOT / "scripts" / "build_samples.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (DOCS / "data.js").read_text(encoding="utf-8") == module.render()


def test_js_version_and_css_match():
    text = (DOCS / "querydiff.js").read_text(encoding="utf-8")
    assert f"var VERSION = '{__version__}';" in text
    assert "var CSS = " + json.dumps(_CSS) + ";" in text


def test_demo_page_is_self_contained():
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    for src in re.findall(r'(?:src|href)="([^"#]+)"', html):
        assert not src.startswith(("http:", "//")), src
        if not src.startswith(("https:", "data:")):
            assert (DOCS / src).exists(), src
    assert "https://" not in "".join(re.findall(r'<script[^>]*src="([^"]+)"', html))
    for name in (
        "sql-wasm.js",
        "sql-wasm.wasm",
        "js-yaml.min.js",
        "sql.js.LICENSE",
        "js-yaml.LICENSE",
    ):
        assert (DOCS / "vendor" / name).exists()
