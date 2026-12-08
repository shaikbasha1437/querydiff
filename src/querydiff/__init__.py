"""querydiff: run the same SQL against a baseline and a candidate database and report what changed."""

from __future__ import annotations

__version__ = "0.1.0"

from .backends import connect
from .compare import compare_results
from .errors import QuerydiffError, SuiteError
from .runner import run_suite
from .suite import Query, Suite, load_suite

__all__ = [
    "Query",
    "QuerydiffError",
    "Suite",
    "SuiteError",
    "__version__",
    "compare_results",
    "connect",
    "load_suite",
    "run_suite",
]
