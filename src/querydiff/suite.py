"""Load a suite of queries from a YAML file or a folder of .sql files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from .compare import DEFAULT_MAX_EXAMPLES, KINDS
from .errors import SuiteError

OPTION_FIELDS = ("key", "ordered", "tolerance", "rel_tolerance", "ignore", "allow", "max_examples")
QUERY_FIELDS = (
    "name",
    "description",
    "sql",
    "file",
    "baseline_sql",
    "candidate_sql",
) + OPTION_FIELDS
SUITE_FIELDS = ("name", "baseline", "candidate", "defaults", "queries")
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
DIRECTIVE_RE = re.compile(r"^\s*--\s*querydiff\s*:(.*)$", re.IGNORECASE)


@dataclass
class Query:
    name: str
    baseline_sql: str
    candidate_sql: str
    description: str = ""
    key: list = field(default_factory=list)
    ordered: bool = False
    tolerance: Any = 0.0
    rel_tolerance: Any = 0.0
    ignore: list = field(default_factory=list)
    allow: list = field(default_factory=list)
    max_examples: int = DEFAULT_MAX_EXAMPLES

    def options(self) -> dict:
        return {
            "key": self.key,
            "ordered": self.ordered,
            "tolerance": self.tolerance,
            "rel_tolerance": self.rel_tolerance,
            "ignore": self.ignore,
            "allow": self.allow,
            "max_examples": self.max_examples,
        }


@dataclass
class Suite:
    queries: list
    name: str = "querydiff"
    baseline: Optional[str] = None
    candidate: Optional[str] = None
    baseline_label: Optional[str] = None
    candidate_label: Optional[str] = None


def _where(name: Optional[str]) -> str:
    return f"query {name!r}" if name else "suite"


def _names(value: Any, label: str, where: str) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        value = [v.strip() for v in value.split(",")]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise SuiteError(f"{where}: {label} must be a column name or a list of names")
    return [v.strip() for v in value]


NUMBER_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def _number(value: Any, label: str, where: str) -> float:
    # YAML 1.1 reads 1e-3 as text, so plain numeric strings are accepted too
    if isinstance(value, str) and NUMBER_RE.match(value.strip()):
        value = float(value.strip())
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value != value
        or value < 0
        or value == float("inf")
    ):
        raise SuiteError(f"{where}: {label} must be a number of 0 or more")
    return value


def _tolerance(value: Any, label: str, where: str) -> Any:
    if value is None:
        return 0.0
    if isinstance(value, dict):
        out = {}
        for col, tol in value.items():
            if not isinstance(col, str) or not col:
                raise SuiteError(f"{where}: {label} keys must be column names")
            out[col] = _number(tol, f"{label} for {col!r}", where)
        return out
    return _number(value, label, where)


def _options(data: dict, where: str) -> dict:
    out: dict = {}
    if "key" in data:
        out["key"] = _names(data["key"], "key", where)
    if "ignore" in data:
        out["ignore"] = _names(data["ignore"], "ignore", where)
    if "allow" in data:
        allow = _names(data["allow"], "allow", where)
        for kind in allow:
            if kind not in KINDS:
                raise SuiteError(
                    f"{where}: unknown allow value {kind!r} (expected one of {', '.join(KINDS)})"
                )
        out["allow"] = allow
    if "ordered" in data:
        if not isinstance(data["ordered"], bool):
            raise SuiteError(f"{where}: ordered must be true or false")
        out["ordered"] = data["ordered"]
    for label in ("tolerance", "rel_tolerance"):
        if label in data:
            out[label] = _tolerance(data[label], label, where)
    if "max_examples" in data:
        value = data["max_examples"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SuiteError(f"{where}: max_examples must be a whole number of 0 or more")
        out["max_examples"] = value
    return out


def _sql(value: Any, label: str, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SuiteError(f"{where}: {label} must be a non-empty SQL string")
    return value.strip()


def suite_from_dict(
    data: Any, base_dir: Optional[Path] = None, overrides: Optional[dict] = None
) -> Suite:
    """Build a suite from parsed YAML. ``file:`` entries are read relative to ``base_dir``."""
    if not isinstance(data, dict):
        raise SuiteError("suite: the top level must be a mapping with a 'queries' list")
    for name in data:
        if name not in SUITE_FIELDS:
            raise SuiteError(f"suite: unknown field {name!r}")
    defaults_raw = data.get("defaults")
    if defaults_raw is None:
        defaults_raw = {}
    if not isinstance(defaults_raw, dict):
        raise SuiteError("suite: defaults must be a mapping")
    for name in defaults_raw:
        if name not in OPTION_FIELDS:
            raise SuiteError(f"suite: unknown field {name!r} in defaults")
    defaults = _options(defaults_raw, "defaults")
    if overrides:
        defaults.update(overrides)
    queries_raw = data.get("queries")
    if not isinstance(queries_raw, list) or not queries_raw:
        raise SuiteError("suite: queries must be a non-empty list")
    queries = []
    seen = set()
    for index, item in enumerate(queries_raw, start=1):
        if not isinstance(item, dict):
            raise SuiteError(f"suite: query {index} must be a mapping")
        name = item.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise SuiteError(
                f"suite: query {index} needs a name made of letters, digits, '_', '-' or '.'"
            )
        where = _where(name)
        if name in seen:
            raise SuiteError(f"{where}: the name is used more than once")
        seen.add(name)
        for field_name in item:
            if field_name not in QUERY_FIELDS:
                raise SuiteError(f"{where}: unknown field {field_name!r}")
        sql = None
        if "sql" in item and "file" in item:
            raise SuiteError(f"{where}: use either sql or file, not both")
        if "sql" in item:
            sql = _sql(item["sql"], "sql", where)
        elif "file" in item:
            if not isinstance(item["file"], str) or not item["file"]:
                raise SuiteError(f"{where}: file must be a path")
            if base_dir is None:
                raise SuiteError(f"{where}: file is not supported here")
            path = (base_dir / item["file"]).resolve()
            try:
                sql = _sql(path.read_text(encoding="utf-8"), "file", where)
            except OSError as exc:
                raise SuiteError(f"{where}: cannot read {item['file']}: {exc.strerror}") from None
        bsql = _sql(item["baseline_sql"], "baseline_sql", where) if "baseline_sql" in item else sql
        csql = (
            _sql(item["candidate_sql"], "candidate_sql", where) if "candidate_sql" in item else sql
        )
        if bsql is None or csql is None:
            raise SuiteError(f"{where}: needs sql (or file), or baseline_sql and candidate_sql")
        description = item.get("description", "")
        if not isinstance(description, str):
            raise SuiteError(f"{where}: description must be text")
        own = _options(item, where)
        if own.get("key") and own.get("ordered"):
            raise SuiteError(f"{where}: ordered cannot be combined with key")
        opts = dict(defaults)
        if own.get("ordered"):
            opts["key"] = []
        if own.get("key"):
            opts["ordered"] = False
        opts.update(own)
        if opts.get("key") and opts.get("ordered"):
            raise SuiteError(f"{where}: ordered cannot be combined with key")
        queries.append(
            Query(
                name=name,
                baseline_sql=bsql,
                candidate_sql=csql,
                description=description.strip(),
                **opts,
            )
        )
    suite_name = data.get("name", "querydiff")
    if not isinstance(suite_name, str) or not suite_name.strip():
        raise SuiteError("suite: name must be text")
    urls = {}
    for side in ("baseline", "candidate"):
        value = data.get(side)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise SuiteError(f"suite: {side} must be a database path or URL")
        urls[side] = value
        urls[f"{side}_label"] = value
    return Suite(queries=queries, name=suite_name.strip(), **urls)


def parse_directives(text: str, where: str) -> dict:
    """Read ``-- querydiff: key=id tolerance=0.01`` lines from the top of a .sql file."""
    raw: dict = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("--"):
            break
        match = DIRECTIVE_RE.match(stripped)
        if not match:
            continue
        for token in match.group(1).split():
            name, sep, value = token.partition("=")
            name = name.strip()
            if not sep or not value:
                raise SuiteError(f"{where}: directive {token!r} must look like name=value")
            if name not in OPTION_FIELDS and name != "description":
                raise SuiteError(f"{where}: unknown directive {name!r}")
            raw[name] = _directive_value(name, value, where)
    return raw


def _directive_value(name: str, value: str, where: str) -> Any:
    if name == "ordered":
        lowered = value.lower()
        if lowered in ("true", "yes", "1"):
            return True
        if lowered in ("false", "no", "0"):
            return False
        raise SuiteError(f"{where}: ordered must be true or false")
    if name == "max_examples":
        try:
            return int(value)
        except ValueError:
            raise SuiteError(f"{where}: max_examples must be a whole number") from None
    if name in ("tolerance", "rel_tolerance"):
        try:
            if ":" in value:
                out = {}
                for part in value.split(","):
                    col, _, tol = part.rpartition(":")
                    out[col] = float(tol)
                return out
            return float(value)
        except ValueError:
            raise SuiteError(f"{where}: {name} must be a number or col:number pairs") from None
    if name == "description":
        return value.replace("_", " ")
    return value


def suite_from_folder(folder: Path, overrides: Optional[dict] = None) -> Suite:
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".sql")
    if not files:
        raise SuiteError(f"suite: no .sql files in {folder}")
    items = []
    for path in files:
        where = f"query {path.stem!r}"
        text = path.read_text(encoding="utf-8")
        item = {"name": path.stem, "sql": text}
        item.update(parse_directives(text, where))
        items.append(item)
    return suite_from_dict(
        {"name": folder.name or "querydiff", "queries": items}, folder, overrides
    )


def load_suite(path: "str | Path", overrides: Optional[dict] = None) -> Suite:
    """Load a YAML suite file or a folder of .sql files.

    ``overrides`` replaces the suite defaults (the command line uses it) but per-query settings
    still win.
    """
    path = Path(path)
    if path.is_dir():
        return suite_from_folder(path, overrides)
    if not path.exists():
        raise SuiteError(f"suite: {path} does not exist")
    if path.suffix.lower() == ".sql":
        where = f"query {path.stem!r}"
        text = path.read_text(encoding="utf-8")
        item = {"name": path.stem, "sql": text}
        item.update(parse_directives(text, where))
        return suite_from_dict({"name": path.stem, "queries": [item]}, path.parent, overrides)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SuiteError(f"suite: {path.name} is not valid YAML: {exc}") from None
    suite = suite_from_dict(data, path.parent, overrides)
    for side in ("baseline", "candidate"):
        value = getattr(suite, side)
        if value and "://" not in value and not value.startswith(":"):
            setattr(suite, side, str((path.parent / value).resolve()))
        elif (
            value
            and value.startswith(("sqlite:///", "duckdb:///"))
            and not value.startswith(("sqlite:////", "duckdb:////"))
        ):
            scheme, rest = value.split(":///", 1)
            setattr(suite, side, f"{scheme}:///{(path.parent / rest).resolve()}")
    return suite
