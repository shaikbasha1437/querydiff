from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture()
def sample_dir(tmp_path):
    from querydiff.sample import write_sample

    write_sample(tmp_path / "sample")
    return tmp_path / "sample"
