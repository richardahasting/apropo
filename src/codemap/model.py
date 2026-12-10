"""Data model shared by extractors, the cache, renderers, and search."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Member:
    """A public method or function belonging to a type."""

    name: str
    signature: str
    summary: str | None
    line: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Member":
        return cls(**d)


@dataclass
class Symbol:
    """A public top-level building block: a type, function, component, or constant."""

    kind: str
    name: str
    path: str
    line: int
    summary: str | None
    module: str
    language: str
    signature: str | None = None
    members: list[Member] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["members"] = [m.to_dict() for m in self.members]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Symbol":
        d = dict(d)
        d["members"] = [Member.from_dict(m) for m in d.get("members", [])]
        return cls(**d)


@dataclass
class FileResult:
    """Everything extracted from one source file."""

    symbols: list[Symbol] = field(default_factory=list)
    # Optional description of the file's module (e.g. from Java's package-info.java).
    module_description: tuple[str, str] | None = None

    def to_dict(self) -> dict:
        return {
            "symbols": [s.to_dict() for s in self.symbols],
            "module_description": list(self.module_description) if self.module_description else None,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "FileResult":
        md = d.get("module_description")
        return cls(
            symbols=[Symbol.from_dict(s) for s in d.get("symbols", [])],
            module_description=tuple(md) if md else None,
        )
