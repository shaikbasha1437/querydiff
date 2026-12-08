from __future__ import annotations

import json
import subprocess
import sys

import pytest

from querydiff import __version__
from querydiff.cli import main


def run(args, capsys):
    code = main(args)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_sample_then_run(tmp_path, capsys):
    folder = tmp_path / "s"
    code, out, _ = run(["sample", "-o", str(folder)], capsys)
    assert code == 0 and "next: querydiff run" in out
    paths = {p: tmp_path / p for p in ("r.json", "r.xml", "r.md", "out/r.html")}
    code, out, _ = run(
        [
            "run", str(folder / "suite.yaml"),
            "--json", str(paths["r.json"]), "--junit", str(paths["r.xml"]),
            "--markdown", str(paths["r.md"]), "--html", str(paths["out/r.html"]),
        ],
        capsys,
    )  # fmt: skip
    assert code == 1
    assert "FAIL: 8 queries, 2 passed, 6 failed, 0 errors" in out
    assert json.loads(paths["r.json"].read_text())["summary"]["failed"] == 6
    assert paths["r.xml"].read_text().startswith("<?xml")
    assert paths["r.md"].read_text().startswith("# querydiff report")
    assert paths["out/r.html"].read_text().startswith("<!doctype html>")


def test_sample_run_flag_and_force(tmp_path, capsys):
    folder = tmp_path / "s"
    code, out, _ = run(["sample", "-o", str(folder), "--run"], capsys)
    assert code == 1 and "FAIL   fct_orders" in out
    code, _, err = run(["sample", "-o", str(folder)], capsys)
    assert code == 2 and "--force" in err
    code, _, _ = run(["sample", "-o", str(folder), "--force"], capsys)
    assert code == 0


def test_formats_and_fail_on(sample_dir, capsys):
    suite = str(sample_dir / "suite.yaml")
    code, out, _ = run(["run", suite, "--format", "json"], capsys)
    assert code == 1 and json.loads(out)["summary"]["queries"] == 8
    code, out, _ = run(["run", suite, "-f", "junit", "--fail-on", "never"], capsys)
    assert code == 0 and out.startswith("<?xml")
    code, out, _ = run(["run", suite, "--fail-on", "error", "--summary-only"], capsys)
    assert code == 0 and "changed rows" not in out
    code, out, _ = run(
        ["run", suite, "--only", "rpt_product_catalog", "--only", "revenue_by_category"], capsys
    )
    assert code == 0 and "PASS: 2 queries" in out


def test_overrides_and_explicit_databases(sample_dir, capsys, monkeypatch):
    monkeypatch.chdir(sample_dir)
    folder = sample_dir / "q"
    folder.mkdir()
    (folder / "catalog.sql").write_text("SELECT name, unit_price FROM rpt_product_catalog\n")
    (folder / "products.sql").write_text("SELECT * FROM dim_products\n")
    common = ["run", str(folder), "-b", "baseline.db", "-c", "candidate.db"]
    code, out, _ = run(common + ["--ordered"], capsys)
    assert code == 1 and "FAIL   catalog" in out and "baseline:  baseline.db" in out
    code, out, _ = run(
        common
        + ["--key", "product_id", "--ignore", "category,category_name", "--only", "products"],
        capsys,
    )
    assert code == 0, out
    code, out, _ = run(
        common
        + [
            "--tolerance",
            "100",
            "--rel-tolerance",
            "0.5",
            "--max-examples",
            "0",
            "--only",
            "catalog",
        ],
        capsys,
    )
    assert code == 0


@pytest.mark.parametrize(
    "extra, message",
    [
        (["--tolerance", "-1"], "--tolerance"),
        (["--rel-tolerance", "-1"], "--rel-tolerance"),
        (["--max-examples", "-1"], "--max-examples"),
        (["--only", "nope"], "no query named 'nope'"),
    ],
)
def test_usage_errors(sample_dir, capsys, extra, message):
    code, _, err = run(["run", str(sample_dir / "suite.yaml")] + extra, capsys)
    assert code == 2 and message in err


def test_missing_databases(tmp_path, capsys):
    (tmp_path / "q.sql").write_text("SELECT 1")
    code, _, err = run(["run", str(tmp_path / "q.sql")], capsys)
    assert code == 2 and "--baseline" in err
    code, _, err = run(["run", str(tmp_path / "q.sql"), "-b", "x.db", "-c", "y.db"], capsys)
    assert code == 2 and "not found" in err
    code, _, err = run(["run", str(tmp_path / "missing.yaml")], capsys)
    assert code == 2 and "does not exist" in err


def test_query_errors_exit_one(sample_dir, capsys):
    (sample_dir / "bad.sql").write_text("SELECT * FROM nope")
    suite = str(sample_dir / "bad.sql")
    args = [
        "run",
        suite,
        "-b",
        str(sample_dir / "baseline.db"),
        "-c",
        str(sample_dir / "candidate.db"),
    ]
    code, out, _ = run(args, capsys)
    assert code == 1 and "ERROR  bad" in out
    code, _, _ = run(args + ["--fail-on", "error"], capsys)
    assert code == 1


def test_url_password_is_redacted(sample_dir, capsys):
    pytest.importorskip("sqlalchemy")
    url = f"sqlite+pysqlite://user:hunter2@/{sample_dir / 'baseline.db'}"
    args = ["run", str(sample_dir / "suite.yaml"), "-b", url, "--only", "dim_products"]
    code, out, err = run(args, capsys)
    assert code == 2 and "hunter2" not in out + err and "user:***@" in err


def test_url_label(sample_dir, capsys):
    pytest.importorskip("sqlalchemy")
    url = f"sqlite:///{sample_dir / 'baseline.db'}"
    url_sa = f"sqlite+pysqlite:///{sample_dir / 'candidate.db'}"
    args = [
        "run",
        str(sample_dir / "suite.yaml"),
        "-b",
        url,
        "-c",
        url_sa,
        "--only",
        "dim_customers",
    ]
    code, out, _ = run(args, capsys)
    assert code == 1 and f"candidate: {url_sa}" in out and f"baseline:  {url}" in out


def test_no_command_and_version(capsys):
    assert main([]) == 2
    with pytest.raises(SystemExit):
        main(["--version"])
    assert __version__ in capsys.readouterr().out


def test_module_entry_point():
    proc = subprocess.run(
        [sys.executable, "-m", "querydiff", "--version"], capture_output=True, text=True
    )
    assert proc.returncode == 0 and proc.stdout.strip() == f"querydiff {__version__}"
