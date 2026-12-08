"""Run every query in a suite on both databases and build the report."""

from __future__ import annotations

from typing import Callable, Optional

from . import __version__
from .compare import KeyColumnError, compare_results
from .suite import Query, Suite


def error_result(query: Query, side: str, message: str) -> dict:
    return {
        "name": query.name,
        "description": query.description,
        "status": "error",
        "error": {"side": side, "message": message},
    }


def compare_query(query: Query, baseline, candidate) -> dict:
    """Compare one query. ``baseline`` and ``candidate`` are ``(columns, rows)`` or an exception."""
    b_err = isinstance(baseline, Exception)
    c_err = isinstance(candidate, Exception)
    if b_err or c_err:
        side = "both" if b_err and c_err else ("baseline" if b_err else "candidate")
        exc = baseline if b_err else candidate
        return error_result(query, side, _message(exc))
    try:
        result = compare_results(baseline, candidate, **query.options())
    except KeyColumnError as exc:
        return error_result(query, exc.side, str(exc))
    out = {"name": query.name, "description": query.description}
    out.update(result)
    out["error"] = None
    return out


def _message(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()
    return text[0] if text else type(exc).__name__


def _run(db, sql: str):
    try:
        return db.execute(sql)
    except Exception as exc:  # noqa: BLE001 - any driver error becomes an "error" result
        return exc


def build_report(suite_name: str, baseline_label: str, candidate_label: str, results: list) -> dict:
    passed = sum(1 for r in results if r["status"] == "pass")
    failed = sum(1 for r in results if r["status"] == "fail")
    errors = sum(1 for r in results if r["status"] == "error")
    status = "error" if errors else ("fail" if failed else "pass")
    return {
        "tool": "querydiff",
        "version": __version__,
        "suite": suite_name,
        "baseline": baseline_label,
        "candidate": candidate_label,
        "summary": {
            "queries": len(results),
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "status": status,
        },
        "queries": results,
    }


def run_suite(
    suite: Suite,
    baseline_db,
    candidate_db,
    *,
    baseline_label: Optional[str] = None,
    candidate_label: Optional[str] = None,
    only: Optional[list] = None,
    progress: Optional[Callable[[dict], None]] = None,
) -> dict:
    """Run ``suite`` against two open databases (see :func:`querydiff.connect`)."""
    results = []
    for query in suite.queries:
        if only and query.name not in only:
            continue
        b = _run(baseline_db, query.baseline_sql)
        c = _run(candidate_db, query.candidate_sql)
        result = compare_query(query, b, c)
        results.append(result)
        if progress:
            progress(result)
    return build_report(
        suite.name,
        baseline_label or getattr(baseline_db, "label", "baseline"),
        candidate_label or getattr(candidate_db, "label", "candidate"),
        results,
    )
