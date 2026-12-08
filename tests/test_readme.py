"""The sample output shown in the README must be what the sample really prints."""

from __future__ import annotations

import re

from conftest import ROOT
from querydiff.cli import main


def test_readme_sample_output_is_current(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["sample"]) == 0
    capsys.readouterr()
    assert main(["run", "querydiff-sample/suite.yaml"]) == 1
    out = capsys.readouterr().out
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(
        r"<!-- sample-output:start -->\n```text\n(.*?)```\n<!-- sample-output:end -->", readme, re.S
    )
    assert block, "sample output markers missing from README"
    assert block.group(1) == out


def test_readme_has_pypi_install_and_badge():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "pip install git+https://github.com/shaikbasha1437/querydiff.git" in readme
    assert "pip install querydiff\n" in readme
    assert (
        "[![PyPI](https://img.shields.io/pypi/v/querydiff)](https://pypi.org/project/querydiff/)"
        in readme
    )
