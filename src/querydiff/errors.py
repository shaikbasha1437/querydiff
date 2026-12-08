"""Exceptions raised by querydiff."""

from __future__ import annotations


class QuerydiffError(Exception):
    """Base class for errors that stop a run before any comparison happens."""


class SuiteError(QuerydiffError):
    """The suite file or folder is missing, unreadable or invalid."""


class ConnectionError_(QuerydiffError):
    """A database could not be opened."""
