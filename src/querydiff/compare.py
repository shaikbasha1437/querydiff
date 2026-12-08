"""Compare two query results: schema, row counts, added and removed rows, changed values."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .values import canonical, canonical_row, delta, to_json, type_class, values_equal

KINDS = ("schema", "row_count", "added_rows", "removed_rows", "changed_values")
DEFAULT_MAX_EXAMPLES = 10


class KeyColumnError(Exception):
    def __init__(self, side: str, column: str):
        super().__init__(f"key column {column!r} is not in the {side} result")
        self.side = side
        self.column = column


def dedupe_columns(columns: Sequence[str]) -> list[str]:
    """Give repeated column names a numeric suffix so every column has a unique name."""
    seen: dict[str, int] = {}
    out: list[str] = []
    for name in columns:
        name = str(name)
        if name in seen:
            seen[name] += 1
            candidate = f"{name}:{seen[name]}"
            while candidate in seen:
                seen[name] += 1
                candidate = f"{name}:{seen[name]}"
            seen[candidate] = 1
            out.append(candidate)
        else:
            seen[name] = 1
            out.append(name)
    return out


def resolve(name: str, columns: Sequence[str]) -> int:
    """Index of a column by exact name, else by a unique case-insensitive match, else -1."""
    for i, col in enumerate(columns):
        if col == name:
            return i
    lowered = name.lower()
    hits = [i for i, col in enumerate(columns) if col.lower() == lowered]
    return hits[0] if len(hits) == 1 else -1


def _tol(spec: Any, column: str) -> float:
    if spec is None:
        return 0.0
    if isinstance(spec, Mapping):
        if column in spec:
            return float(spec[column])
        lowered = column.lower()
        for name, value in spec.items():
            if name != "*" and name.lower() == lowered:
                return float(value)
        return float(spec.get("*", 0.0))
    return float(spec)


def _drop(columns: list[str], rows: list[list], ignore: Sequence[str]):
    drop = set()
    for name in ignore:
        idx = resolve(name, columns)
        if idx >= 0:
            drop.add(idx)
    if not drop:
        return columns, rows
    keep = [i for i in range(len(columns)) if i not in drop]
    return [columns[i] for i in keep], [[row[i] for i in keep] for row in rows]


def _types(rows: list[list], idx: int) -> str:
    seen = sorted({t for t in (type_class(row[idx]) for row in rows) if t is not None})
    return "/".join(seen)


class _Tracker:
    def __init__(self, columns: list[str]):
        self.columns = columns
        self.changed_rows = [0] * len(columns)
        self.max_delta: list[Any] = [None] * len(columns)
        self.tolerated_cells = 0
        self.tolerated_max: Any = None

    def note_tolerated(self, a: Any, b: Any) -> None:
        self.tolerated_cells += 1
        d = delta(a, b)
        if d is not None:
            d = abs(d)
            if self.tolerated_max is None or d > self.tolerated_max:
                self.tolerated_max = d

    def note_changed(self, col: int, a: Any, b: Any) -> None:
        self.changed_rows[col] += 1
        d = delta(a, b)
        if d is not None:
            d = abs(d)
            if self.max_delta[col] is None or d > self.max_delta[col]:
                self.max_delta[col] = d


def _compare_cells(pairs, brow, crow, tracker, abs_tols, rel_tols):
    """Compare value cells. ``pairs`` lists (tracker index, baseline idx, candidate idx)."""
    changes = []
    for t, bi, ci in pairs:
        a, b = brow[bi], crow[ci]
        if values_equal(a, b):
            continue
        if values_equal(a, b, abs_tols[t], rel_tols[t]):
            tracker.note_tolerated(a, b)
            continue
        tracker.note_changed(t, a, b)
        d = delta(a, b)
        changes.append(
            {
                "column": tracker.columns[t],
                "baseline": to_json(a),
                "candidate": to_json(b),
                "delta": to_json(d) if d is not None else None,
            }
        )
    return changes


def compare_results(
    baseline: tuple[Sequence[str], Sequence[Sequence[Any]]],
    candidate: tuple[Sequence[str], Sequence[Sequence[Any]]],
    *,
    key: Sequence[str] = (),
    ordered: bool = False,
    tolerance: Any = 0.0,
    rel_tolerance: Any = 0.0,
    ignore: Sequence[str] = (),
    allow: Sequence[str] = (),
    max_examples: int = DEFAULT_MAX_EXAMPLES,
) -> dict:
    """Compare two results given as ``(columns, rows)`` with normalised values.

    Returns a JSON-ready dict. Raises :class:`KeyColumnError` when a key column is missing.
    """
    bcols = dedupe_columns(baseline[0])
    ccols = dedupe_columns(candidate[0])
    brows = [list(r) for r in baseline[1]]
    crows = [list(r) for r in candidate[1]]
    bcols, brows = _drop(bcols, brows, ignore)
    ccols, crows = _drop(ccols, crows, ignore)

    common = [c for c in bcols if c in ccols]
    removed_cols = [c for c in bcols if c not in ccols]
    added_cols = [c for c in ccols if c not in bcols]
    order_changed = [c for c in ccols if c in bcols] != common
    type_changes = []
    for col in common:
        bt = _types(brows, bcols.index(col))
        ct = _types(crows, ccols.index(col))
        if bt and ct and bt != ct:
            type_changes.append({"column": col, "baseline": bt, "candidate": ct})

    key_b: list[int] = []
    key_c: list[int] = []
    for name in key:
        bi = resolve(name, bcols)
        if bi < 0:
            raise KeyColumnError("baseline", name)
        ci = resolve(name, ccols)
        if ci < 0:
            raise KeyColumnError("candidate", name)
        key_b.append(bi)
        key_c.append(ci)
    key_names = [bcols[i] for i in key_b]

    value_cols = [c for c in common if bcols.index(c) not in key_b]
    tracker = _Tracker(value_cols)
    abs_tols = [_tol(tolerance, c) for c in value_cols]
    rel_tols = [_tol(rel_tolerance, c) for c in value_cols]
    pairs = [(t, bcols.index(c), ccols.index(c)) for t, c in enumerate(value_cols)]

    added: list[dict] = []
    removed: list[dict] = []
    changed: list[dict] = []
    n_added = n_removed = n_changed = n_matched = 0
    duplicate_keys = None

    def keep(bucket: list, item: dict) -> None:
        if len(bucket) < max_examples:
            bucket.append(item)

    def jrow(row):
        return [to_json(v) for v in row]

    if key_b:
        mode = "keyed"
        bgroups: dict[tuple, list[int]] = {}
        for i, row in enumerate(brows):
            bgroups.setdefault(tuple(canonical(row[k]) for k in key_b), []).append(i)
        cgroups: dict[tuple, list[int]] = {}
        for i, row in enumerate(crows):
            cgroups.setdefault(tuple(canonical(row[k]) for k in key_c), []).append(i)
        duplicate_keys = {
            "baseline": sum(1 for v in bgroups.values() if len(v) > 1),
            "candidate": sum(1 for v in cgroups.values() if len(v) > 1),
        }
        seen: dict[tuple, int] = {}
        for row in brows:
            k = tuple(canonical(row[i]) for i in key_b)
            occ = seen.get(k, 0)
            seen[k] = occ + 1
            partners = cgroups.get(k, [])
            if occ >= len(partners):
                n_removed += 1
                keep(
                    removed,
                    {"key": jrow(row[i] for i in key_b), "position": None, "row": jrow(row)},
                )
                continue
            crow = crows[partners[occ]]
            changes = _compare_cells(pairs, row, crow, tracker, abs_tols, rel_tols)
            if changes:
                n_changed += 1
                keep(
                    changed,
                    {"key": jrow(row[i] for i in key_b), "position": None, "changes": changes},
                )
            else:
                n_matched += 1
        seen = {}
        for row in crows:
            k = tuple(canonical(row[i]) for i in key_c)
            occ = seen.get(k, 0)
            seen[k] = occ + 1
            if occ >= len(bgroups.get(k, [])):
                n_added += 1
                keep(
                    added,
                    {"key": jrow(row[i] for i in key_c), "position": None, "row": jrow(row)},
                )
    elif ordered:
        mode = "ordered"
        for i in range(max(len(brows), len(crows))):
            if i >= len(crows):
                n_removed += 1
                keep(removed, {"key": None, "position": i + 1, "row": jrow(brows[i])})
            elif i >= len(brows):
                n_added += 1
                keep(added, {"key": None, "position": i + 1, "row": jrow(crows[i])})
            else:
                changes = _compare_cells(pairs, brows[i], crows[i], tracker, abs_tols, rel_tols)
                if changes:
                    n_changed += 1
                    keep(changed, {"key": None, "position": i + 1, "changes": changes})
                else:
                    n_matched += 1
    else:
        mode = "unordered"
        bproj = [bcols.index(c) for c in common]
        cproj = [ccols.index(c) for c in common]
        pool: dict[tuple, list[int]] = {}
        for i, row in enumerate(crows):
            pool.setdefault(canonical_row(row[j] for j in cproj), []).append(i)
        used = [False] * len(crows)
        left_b: list[int] = []
        for i, row in enumerate(brows):
            hits = pool.get(canonical_row(row[j] for j in bproj))
            if hits:
                used[hits.pop(0)] = True
                n_matched += 1
            else:
                left_b.append(i)
        left_c = [i for i in range(len(crows)) if not used[i]]
        all_tols = [_tol(tolerance, c) for c in common]
        all_rels = [_tol(rel_tolerance, c) for c in common]
        if left_b and left_c and (any(all_tols) or any(all_rels)):
            still_b = []
            for bi in left_b:
                match = -1
                for pos, ci in enumerate(left_c):
                    if all(
                        values_equal(brows[bi][bj], crows[ci][cj], all_tols[t], all_rels[t])
                        for t, (bj, cj) in enumerate(zip(bproj, cproj))
                    ):
                        match = pos
                        break
                if match < 0:
                    still_b.append(bi)
                    continue
                ci = left_c.pop(match)
                n_matched += 1
                for bj, cj in zip(bproj, cproj):
                    if not values_equal(brows[bi][bj], crows[ci][cj]):
                        tracker.note_tolerated(brows[bi][bj], crows[ci][cj])
            left_b = still_b
        for i in left_b:
            n_removed += 1
            keep(removed, {"key": None, "position": None, "row": jrow(brows[i])})
        for i in left_c:
            n_added += 1
            keep(added, {"key": None, "position": None, "row": jrow(crows[i])})

    differences = []
    if added_cols or removed_cols or type_changes:
        differences.append("schema")
    if len(brows) != len(crows):
        differences.append("row_count")
    if n_added:
        differences.append("added_rows")
    if n_removed:
        differences.append("removed_rows")
    if n_changed:
        differences.append("changed_values")
    allowed = [k for k in KINDS if k in allow]
    failures = [k for k in differences if k not in allowed]

    return {
        "status": "fail" if failures else "pass",
        "mode": mode,
        "key": key_names,
        "failures": failures,
        "differences": differences,
        "allowed": allowed,
        "columns": {"baseline": bcols, "candidate": ccols},
        "row_count": {
            "baseline": len(brows),
            "candidate": len(crows),
            "delta": len(crows) - len(brows),
        },
        "schema": {
            "added": added_cols,
            "removed": removed_cols,
            "type_changes": type_changes,
            "order_changed": order_changed,
        },
        "rows": {
            "matched": n_matched,
            "changed": n_changed,
            "added": n_added,
            "removed": n_removed,
        },
        "changed_columns": [
            {
                "column": c,
                "rows": tracker.changed_rows[t],
                "max_abs_delta": to_json(tracker.max_delta[t]),
            }
            for t, c in enumerate(value_cols)
            if tracker.changed_rows[t]
        ],
        "tolerated": {
            "cells": tracker.tolerated_cells,
            "max_abs_delta": to_json(tracker.tolerated_max),
        },
        "duplicate_keys": duplicate_keys,
        "examples": {"added": added, "removed": removed, "changed": changed},
    }
