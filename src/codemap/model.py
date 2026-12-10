"""The catalog's data model.

Extractors produce these from one file at a time. They are plain dataclasses on
purpose: a worker process returns them to the parent (so they must pickle), and
the per-file cache stores them as JSON.
"""

from __future__ import annotations

from dataclasses import dataclass, field

NO_SUMMARY = "(no summary)"


@dataclass
class Member:
    """A public method or function belonging to a type."""

    name: str
    signature: str  # e.g. "format(LocalDate start, LocalDate end): String"
    line: int  # 1-based
    summary: str | None = None  # None means no doc comment


@dataclass
class TypeEntry:
    """A public type (class, interface, enum, record, ...) and its public members.

    Top-level functions in languages that have them (TypeScript) are grouped
    under a synthetic entry for their file; see the extractor.
    """

    name: str
    kind: str  # "class", "interface", "enum", "record", "type", "functions"
    path: str  # relative to the repo root, forward slashes
    line: int  # 1-based
    module: str  # package (Java) or directory (TypeScript); groups entries into per-module files
    summary: str | None = None
    # Extra shape worth showing on the type's own line, or None:
    # record components "Point(double x, double y)", type parameters "Cache<K, V>".
    signature: str | None = None
    members: list[Member] = field(default_factory=list)

    @property
    def has_summary(self) -> bool:
        return self.summary is not None
