"""Command line: ``querydiff run``, ``querydiff sample``."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from .backends import connect, redact
from .errors import QuerydiffError
from .report import RENDERERS
from .runner import run_suite
from .sample import write_sample
from .suite import load_suite

EXIT_OK = 0
EXIT_REGRESSION = 1
EXIT_USAGE = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="querydiff",
        description=(
            "Run the same SQL queries against a baseline and a candidate database and report "
            "row count changes, added and removed rows, changed values and schema changes."
        ),
    )
    parser.add_argument("--version", action="version", version=f"querydiff {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="command")

    run = sub.add_parser(
        "run",
        help="compare a suite of queries between two databases",
        description="Compare a suite (a YAML file, a .sql file or a folder of .sql files).",
    )
    run.add_argument("suite", help="suite.yaml, a .sql file, or a folder of .sql files")
    run.add_argument("-b", "--baseline", help="baseline database: a SQLite path or a URL")
    run.add_argument("-c", "--candidate", help="candidate database: a SQLite path or a URL")
    run.add_argument(
        "--key",
        action="append",
        default=None,
        metavar="COLUMN",
        help="default key column (repeat or comma-separate for a composite key)",
    )
    run.add_argument(
        "--ordered",
        action="store_true",
        default=None,
        help="compare rows by position when a query has no key",
    )
    run.add_argument(
        "--tolerance", type=float, metavar="X", help="default absolute tolerance for numbers"
    )
    run.add_argument(
        "--rel-tolerance",
        type=float,
        metavar="X",
        help="default relative tolerance for numbers (0.001 = 0.1%%)",
    )
    run.add_argument(
        "--ignore",
        action="append",
        metavar="COLUMN",
        help="column to leave out of every comparison (repeatable)",
    )
    run.add_argument(
        "--max-examples",
        type=int,
        metavar="N",
        help="example rows kept per difference (default 10)",
    )
    run.add_argument(
        "--only", action="append", metavar="NAME", help="run only this query (repeatable)"
    )
    run.add_argument(
        "-f",
        "--format",
        choices=sorted(RENDERERS),
        default="text",
        help="what to print on stdout (default text)",
    )
    run.add_argument("--json", metavar="PATH", help="also write the JSON report here")
    run.add_argument("--junit", metavar="PATH", help="also write a JUnit XML report here")
    run.add_argument("--markdown", metavar="PATH", help="also write a Markdown report here")
    run.add_argument("--html", metavar="PATH", help="also write an HTML report here")
    run.add_argument(
        "--fail-on",
        choices=("any", "error", "never"),
        default="any",
        help="exit 1 on regressions or errors (any, the default), on query errors only, or never",
    )
    run.add_argument(
        "--summary-only",
        action="store_true",
        help="text output: one line per query, no example rows",
    )

    sample = sub.add_parser(
        "sample",
        help="write the bundled sample (two SQLite databases and a suite)",
        description="Write baseline.db, candidate.db and suite.yaml with five planted regressions.",
    )
    sample.add_argument("-o", "--output", default="querydiff-sample", help="folder to write to")
    sample.add_argument("--force", action="store_true", help="overwrite existing files")
    sample.add_argument("--run", action="store_true", help="run the suite right after writing it")
    return parser  # fmt: skip


def _overrides(args) -> dict:
    out: dict = {}
    if args.key:
        out["key"] = [k.strip() for item in args.key for k in item.split(",") if k.strip()]
        out["ordered"] = False
    elif args.ordered:
        out["ordered"] = True
    if args.tolerance is not None:
        if args.tolerance < 0:
            raise QuerydiffError("--tolerance must be 0 or more")
        out["tolerance"] = args.tolerance
    if args.rel_tolerance is not None:
        if args.rel_tolerance < 0:
            raise QuerydiffError("--rel-tolerance must be 0 or more")
        out["rel_tolerance"] = args.rel_tolerance
    if args.ignore:
        out["ignore"] = [k.strip() for item in args.ignore for k in item.split(",") if k.strip()]
    if args.max_examples is not None:
        if args.max_examples < 0:
            raise QuerydiffError("--max-examples must be 0 or more")
        out["max_examples"] = args.max_examples
    return out


def _label(value: str) -> str:
    if "://" in value:
        return redact(value)
    try:
        rel = os.path.relpath(value)
    except ValueError:  # pragma: no cover - different drive on Windows
        return value
    return value if rel.startswith("..") else rel


def _write(path: str, text: str) -> None:
    target = Path(path)
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def cmd_run(args, out=None) -> int:
    out = out or sys.stdout
    suite = load_suite(args.suite, _overrides(args))
    baseline_url = args.baseline or suite.baseline
    candidate_url = args.candidate or suite.candidate
    if not baseline_url or not candidate_url:
        raise QuerydiffError(
            "set the databases with --baseline and --candidate (or baseline:/candidate: in the suite)"
        )
    if args.only:
        names = {q.name for q in suite.queries}
        missing = [n for n in args.only if n not in names]
        if missing:
            raise QuerydiffError("no query named " + ", ".join(repr(n) for n in missing))
    b_label = (
        _label(args.baseline) if args.baseline else _label(suite.baseline_label and baseline_url)
    )
    c_label = (
        _label(args.candidate)
        if args.candidate
        else _label(suite.candidate_label and candidate_url)
    )
    with connect(baseline_url, b_label) as bdb, connect(candidate_url, c_label) as cdb:
        report = run_suite(suite, bdb, cdb, only=args.only)
    if args.format == "text":
        from .report import render_text

        out.write(render_text(report, details=not args.summary_only))
    else:
        out.write(RENDERERS[args.format](report))
    for fmt in ("json", "junit", "markdown", "html"):
        path = getattr(args, fmt)
        if path:
            _write(path, RENDERERS[fmt](report))
    status = report["summary"]
    if args.fail_on == "never":
        return EXIT_OK
    if args.fail_on == "error":
        return EXIT_REGRESSION if status["errors"] else EXIT_OK
    return EXIT_REGRESSION if status["failed"] or status["errors"] else EXIT_OK


def cmd_sample(args, out=None) -> int:
    out = out or sys.stdout
    folder = Path(args.output)
    paths = write_sample(folder, force=args.force)
    for path in paths:
        out.write(f"wrote {path}\n")
    suite_path = paths[2]
    if not args.run:
        out.write(f"\nnext: querydiff run {suite_path}\n")
        return EXIT_OK
    out.write("\n")
    run_args = _parser().parse_args(["run", str(suite_path)])
    return cmd_run(run_args, out)


def main(argv: Optional[list] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    try:
        if args.command == "run":
            return cmd_run(args)
        return cmd_sample(args)
    except (QuerydiffError, FileExistsError) as exc:
        sys.stderr.write(f"querydiff: {exc}\n")
        return EXIT_USAGE
