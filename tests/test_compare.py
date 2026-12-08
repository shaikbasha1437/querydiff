from __future__ import annotations

import pytest

from querydiff.compare import KeyColumnError, compare_results, dedupe_columns, resolve


def r(cols, *rows):
    return (cols, [list(x) for x in rows])


def test_identical_unordered_passes_even_when_order_differs():
    a = r(["id", "v"], (1, "a"), (2, "b"))
    b = r(["id", "v"], (2, "b"), (1, "a"))
    res = compare_results(a, b)
    assert res["status"] == "pass" and res["mode"] == "unordered"
    assert res["rows"] == {"matched": 2, "changed": 0, "added": 0, "removed": 0}
    assert res["differences"] == [] and res["duplicate_keys"] is None


def test_unordered_counts_duplicates_as_a_multiset():
    a = r(["v"], (1,), (1,), (2,))
    b = r(["v"], (1,), (2,), (2,))
    res = compare_results(a, b)
    assert res["rows"]["added"] == 1 and res["rows"]["removed"] == 1
    assert res["examples"]["added"][0]["row"] == [2]
    assert res["failures"] == ["added_rows", "removed_rows"]


def test_unordered_tolerance_matching():
    a = r(["k", "v"], ("x", 1.0), ("y", 2.0))
    b = r(["k", "v"], ("y", 2.004), ("x", 1.0))
    assert compare_results(a, b)["status"] == "fail"
    res = compare_results(a, b, tolerance=0.01)
    assert res["status"] == "pass"
    assert res["tolerated"]["cells"] == 1
    assert res["tolerated"]["max_abs_delta"] == pytest.approx(0.004)
    res = compare_results(a, r(["k", "v"], ("y", 2.5), ("x", 1.0)), tolerance=0.01)
    assert res["rows"]["added"] == 1 and res["rows"]["removed"] == 1


def test_keyed_added_removed_changed():
    a = r(["id", "name", "amount"], (1, "a", 10), (2, "b", 20), (3, "c", 30))
    b = r(["id", "name", "amount"], (1, "a", 10), (3, "c", 33.5), (4, "d", 40))
    res = compare_results(a, b, key=["id"])
    assert res["mode"] == "keyed" and res["key"] == ["id"]
    assert res["rows"] == {"matched": 1, "changed": 1, "added": 1, "removed": 1}
    assert res["examples"]["removed"] == [{"key": [2], "position": None, "row": [2, "b", 20]}]
    assert res["examples"]["added"] == [{"key": [4], "position": None, "row": [4, "d", 40]}]
    assert res["examples"]["changed"] == [
        {
            "key": [3],
            "position": None,
            "changes": [{"column": "amount", "baseline": 30, "candidate": 33.5, "delta": 3.5}],
        }
    ]
    assert res["changed_columns"] == [{"column": "amount", "rows": 1, "max_abs_delta": 3.5}]
    assert res["failures"] == ["added_rows", "removed_rows", "changed_values"]
    assert "row_count" not in res["differences"]


def test_keyed_text_change_has_no_delta_and_null_handling():
    a = r(["id", "region"], (1, None), (2, "x"))
    b = r(["id", "region"], (1, "Unknown"), (2, "x"))
    res = compare_results(a, b, key="id".split())
    change = res["examples"]["changed"][0]["changes"][0]
    assert change == {"column": "region", "baseline": None, "candidate": "Unknown", "delta": None}
    assert res["changed_columns"][0]["max_abs_delta"] is None


def test_composite_key_and_duplicates():
    a = r(["o", "l", "q"], (1, 1, 5), (1, 2, 6))
    b = r(["o", "l", "q"], (1, 1, 5), (1, 2, 6), (1, 2, 6))
    res = compare_results(a, b, key=["o", "l"])
    assert res["duplicate_keys"] == {"baseline": 0, "candidate": 1}
    assert res["rows"]["added"] == 1
    assert res["examples"]["added"][0]["key"] == [1, 2]
    assert res["failures"] == ["row_count", "added_rows"]


def test_key_matching_is_numeric_and_case_insensitive():
    a = r(["ID", "v"], (1, "a"))
    b = r(["id", "v"], (1.0, "a"))
    res = compare_results(a, b, key=["id"])
    assert res["status"] == "fail"  # ID vs id is a schema change
    assert res["schema"]["added"] == ["id"] and res["schema"]["removed"] == ["ID"]
    assert res["rows"]["matched"] == 1


def test_missing_key_column():
    with pytest.raises(KeyColumnError) as info:
        compare_results(r(["a"], (1,)), r(["a"], (1,)), key=["id"])
    assert info.value.side == "baseline"
    with pytest.raises(KeyColumnError) as info:
        compare_results(r(["id"], (1,)), r(["a"], (1,)), key=["id"])
    assert info.value.side == "candidate"
    assert "candidate" in str(info.value)


def test_ordered_mode():
    a = r(["v"], (1,), (2,), (3,))
    b = r(["v"], (1,), (3,))
    res = compare_results(a, b, ordered=True)
    assert res["mode"] == "ordered"
    assert res["rows"] == {"matched": 1, "changed": 1, "added": 0, "removed": 1}
    assert res["examples"]["changed"][0]["position"] == 2
    assert res["examples"]["removed"][0] == {"key": None, "position": 3, "row": [3]}
    res = compare_results(b, a, ordered=True)
    assert res["examples"]["added"][0]["position"] == 3


def test_schema_changes_and_type_changes():
    a = r(["id", "a", "b", "n"], (1, 1, 2, 5))
    b = r(["id", "b", "c", "n"], (1, 2, 3, "5"))
    res = compare_results(a, b, key=["id"])
    assert res["schema"]["removed"] == ["a"] and res["schema"]["added"] == ["c"]
    assert res["schema"]["type_changes"] == [
        {"column": "n", "baseline": "number", "candidate": "text"}
    ]
    assert res["failures"][0] == "schema"
    res = compare_results(r(["a", "b"], (1, 2)), r(["b", "a"], (2, 1)))
    assert res["schema"]["order_changed"] is True and res["status"] == "pass"


def test_ignore_allow_and_examples_limit():
    a = r(["id", "updated_at", "v"], *[(i, "t1", i) for i in range(20)])
    b = r(["id", "UPDATED_AT", "v"], *[(i, "t2", i + 1) for i in range(20)])
    res = compare_results(a, b, key=["id"], ignore=["updated_at"], max_examples=3)
    assert res["columns"]["baseline"] == ["id", "v"]
    assert res["rows"]["changed"] == 20 and len(res["examples"]["changed"]) == 3
    res = compare_results(a, b, key=["id"], ignore=["updated_at"], allow=["changed_values"])
    assert res["status"] == "pass" and res["allowed"] == ["changed_values"]
    assert res["differences"] == ["changed_values"] and res["failures"] == []


def test_per_column_tolerance():
    a = r(["id", "x", "y"], (1, 1.0, 1.0))
    b = r(["id", "x", "y"], (1, 1.05, 1.05))
    res = compare_results(a, b, key=["id"], tolerance={"X": 0.1})
    assert [c["column"] for c in res["changed_columns"]] == ["y"]
    res = compare_results(a, b, key=["id"], tolerance={"x": 0.1, "*": 0.06})
    assert res["status"] == "pass"
    res = compare_results(a, b, key=["id"], rel_tolerance=0.1)
    assert res["status"] == "pass"


def test_dedupe_and_resolve():
    assert dedupe_columns(["a", "a", "a:2", "b"]) == ["a", "a:2", "a:2:2", "b"]
    assert dedupe_columns(["a", "a:2", "a"]) == ["a", "a:2", "a:3"]
    assert resolve("x", ["A", "X"]) == 1
    assert resolve("a", ["A", "b"]) == 0
    assert resolve("a", ["A", "a "]) == 0
    assert resolve("q", ["A", "b"]) == -1
    assert resolve("a", ["Ab", "AB"]) == -1


def test_empty_results():
    res = compare_results(r(["a"]), r(["a"]))
    assert res["status"] == "pass" and res["row_count"]["baseline"] == 0
