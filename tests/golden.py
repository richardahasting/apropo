"""Golden-file helper: compare extractor output with a checked-in JSON file.

Regenerate after an intended change with:
    CODEMAP_UPDATE_GOLDEN=1 .venv/bin/python -m pytest -q
then review the diff of the .json file before committing it.
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

from codemap.extract import extract_file


def extract_tree(language: str, root: Path) -> list[dict]:
    """Extract every file under ``root``, sorted by path, as plain dicts."""
    entries = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        entries.extend(dataclasses.asdict(e) for e in extract_file(language, path, rel))
    return entries


def assert_golden(actual: list[dict], golden_path: Path) -> None:
    text = json.dumps(actual, indent=2, ensure_ascii=False) + "\n"
    if os.environ.get("CODEMAP_UPDATE_GOLDEN") == "1" or not golden_path.exists():
        golden_path.write_text(text, encoding="utf-8")
        return
    expected = golden_path.read_text(encoding="utf-8")
    assert text == expected, f"output differs from {golden_path}; see the module docstring to regenerate"
