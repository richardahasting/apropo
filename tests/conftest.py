import shutil
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = Path(__file__).parent / "golden"
STAMP = "2026-01-01 00:00"


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    """A fresh copy of the sample project, so tests can build and edit freely."""
    dest = tmp_path / "sample"
    shutil.copytree(FIXTURES / "sample", dest, ignore=shutil.ignore_patterns(".codemap"))
    return dest
