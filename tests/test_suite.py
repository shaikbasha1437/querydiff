from __future__ import annotations

import pytest

from conftest import FIXTURES
from querydiff.errors import SuiteError
from querydiff.suite import load_suite, parse_directives, suite_from_dict


def q(**kw):
    item = {"name": "q1", "sql": "SELECT 1"}
    item.update(kw)
    return {"queries": [item]}


def test_minimal_suite_defaults():
    suite = suite_from_dict(q())
    query = suite.queries[0]
    assert suite.name == "querydiff" and suite.baseline is None
    assert query.baseline_sql == query.candidate_sql == "SELECT 1"
    assert query.options() == {
        "key": [],
        "ordered": False,
        "tolerance": 0.0,
        "rel_tolerance": 0.0,
        "ignore": [],
        "allow": [],
        "max_examples": 10,
    }


def test_defaults_overrides_and_query_settings():
    data = {
        "name": "s",
        "defaults": {"key": "id", "tolerance": 0.5, "max_examples": 3},
        "queries": [
            {"name": "a", "sql": "SELECT 1"},
            {"name": "b", "sql": "SELECT 1", "key": ["x", "y"], "tolerance": {"v": "1e-3"}},
            {"name": "c", "sql": "SELECT 1", "ordered": True},
        ],
    }
    suite = suite_from_dict(data, overrides={"rel_tolerance": 0.1})
    a, b, c = suite.queries
    assert a.key == ["id"] and a.tolerance == 0.5 and a.max_examples == 3 and a.rel_tolerance == 0.1
    assert b.key == ["x", "y"] and b.tolerance == {"v": 0.001}
    assert c.key == [] and c.ordered is True
    suite = suite_from_dict(
        {"defaults": {"ordered": True}, "queries": [{"name": "k", "sql": "S", "key": "id"}]}
    )
    assert suite.queries[0].ordered is False


def test_baseline_and_candidate_sql():
    item = {"name": "r", "baseline_sql": "SELECT * FROM old", "candidate_sql": "SELECT * FROM new"}
    suite = suite_from_dict({"queries": [item]})
    assert suite.queries[0].baseline_sql == "SELECT * FROM old"
    suite = suite_from_dict(q(candidate_sql="SELECT 2"))
    assert (
        suite.queries[0].baseline_sql == "SELECT 1" and suite.queries[0].candidate_sql == "SELECT 2"
    )


@pytest.mark.parametrize(
    "data, message",
    [
        ([], "top level must be a mapping"),
        ({"queries": []}, "non-empty list"),
        ({"queries": [1]}, "query 1 must be a mapping"),
        ({"queries": [{"name": "bad name", "sql": "x"}]}, "needs a name"),
        ({"queries": [{"name": "a", "sql": "x"}, {"name": "a", "sql": "y"}]}, "more than once"),
        ({"queries": [{"name": "a", "sql": "x", "colour": 1}]}, "unknown field 'colour'"),
        ({"queries": [{"name": "a"}]}, "needs sql"),
        ({"queries": [{"name": "a", "sql": " "}]}, "non-empty SQL"),
        ({"queries": [{"name": "a", "sql": "x", "file": "y"}]}, "either sql or file"),
        ({"queries": [{"name": "a", "file": "y.sql"}]}, "not supported here"),
        ({"queries": [{"name": "a", "file": 3}]}, "file must be a path"),
        ({"bogus": 1, "queries": []}, "unknown field 'bogus'"),
        ({"defaults": [], "queries": []}, "defaults must be a mapping"),
        ({"defaults": {"sql": "x"}, "queries": []}, "unknown field 'sql' in defaults"),
        (q(key=3), "key must be a column name"),
        (q(ignore=[""]), "ignore must be"),
        (q(allow=["everything"]), "unknown allow value 'everything'"),
        (q(ordered="yes"), "ordered must be true or false"),
        (q(tolerance=-1), "tolerance must be a number"),
        (q(tolerance="lots"), "tolerance must be a number"),
        (q(tolerance=True), "tolerance must be a number"),
        (q(tolerance={"": 1}), "keys must be column names"),
        (q(rel_tolerance={"a": -1}), "rel_tolerance for 'a'"),
        (q(max_examples=1.5), "max_examples must be a whole number"),
        (q(description=3), "description must be text"),
        (q(key="id", ordered=True), "ordered cannot be combined with key"),
        ({"name": "", "queries": [{"name": "a", "sql": "x"}]}, "name must be text"),
        ({"baseline": 3, "queries": [{"name": "a", "sql": "x"}]}, "baseline must be"),
    ],
)
def test_suite_errors(data, message):
    with pytest.raises(SuiteError, match=message.replace("(", r"\(")):
        suite_from_dict(data)


def test_folder_suite_and_directives():
    suite = load_suite(FIXTURES / "sqlfolder")
    assert [x.name for x in suite.queries] == ["a_counts", "b_items", "c_list"]
    a, b, c = suite.queries
    assert a.key == ["name"] and a.allow == ["row_count", "changed_values"] and a.max_examples == 2
    assert b.tolerance == {"price": 0.01} and b.ignore == ["note"] and b.description == "all items"
    assert c.ordered is True
    single = load_suite(FIXTURES / "sqlfolder" / "c_list.sql", overrides={"tolerance": 0.2})
    assert single.queries[0].ordered and single.queries[0].tolerance == 0.2


@pytest.mark.parametrize(
    "text, message",
    [
        ("-- querydiff: key\nSELECT 1", "name=value"),
        ("-- querydiff: colour=red\nSELECT 1", "unknown directive"),
        ("-- querydiff: ordered=maybe\nSELECT 1", "ordered must be"),
        ("-- querydiff: max_examples=x\nSELECT 1", "whole number"),
        ("-- querydiff: tolerance=x\nSELECT 1", "tolerance must be"),
    ],
)
def test_bad_directives(text, message):
    with pytest.raises(SuiteError, match=message):
        parse_directives(text, "query 'x'")


def test_directives_stop_at_first_sql_line():
    text = "\n-- querydiff: ordered=no\nSELECT 1\n-- querydiff: colour=red\n"
    assert parse_directives(text, "q") == {"ordered": False}
    assert parse_directives("-- querydiff: ordered=1 rel_tolerance=0.5", "q") == {
        "ordered": True,
        "rel_tolerance": 0.5,
    }


def test_yaml_suite_files_and_paths(tmp_path):
    (tmp_path / "q.sql").write_text("SELECT 7")
    (tmp_path / "suite.yaml").write_text(
        "baseline: a.db\ncandidate: sqlite:///b.db\nqueries:\n  - name: x\n    file: q.sql\n"
    )
    suite = load_suite(tmp_path / "suite.yaml")
    assert suite.queries[0].baseline_sql == "SELECT 7"
    assert suite.baseline == str((tmp_path / "a.db").resolve())
    assert suite.candidate == f"sqlite:///{(tmp_path / 'b.db').resolve()}"
    assert suite.baseline_label == "a.db"
    (tmp_path / "abs.yaml").write_text(
        "baseline: sqlite:////tmp/x.db\ncandidate: postgresql://u@h/db\nqueries:\n  - name: x\n    sql: S\n"
    )
    suite = load_suite(tmp_path / "abs.yaml")
    assert suite.baseline == "sqlite:////tmp/x.db" and suite.candidate == "postgresql://u@h/db"


def test_yaml_suite_errors(tmp_path):
    with pytest.raises(SuiteError, match="does not exist"):
        load_suite(tmp_path / "missing.yaml")
    (tmp_path / "bad.yaml").write_text("queries: [unclosed")
    with pytest.raises(SuiteError, match="not valid YAML"):
        load_suite(tmp_path / "bad.yaml")
    (tmp_path / "missing_file.yaml").write_text("queries:\n  - name: x\n    file: nope.sql\n")
    with pytest.raises(SuiteError, match="cannot read nope.sql"):
        load_suite(tmp_path / "missing_file.yaml")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SuiteError, match="no .sql files"):
        load_suite(empty)
