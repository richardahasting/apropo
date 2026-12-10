"""Extract public types and methods from Java source."""

from __future__ import annotations

import re

import tree_sitter

from ..model import FileResult, Member, Symbol
from .common import doc_summary, line_of, parser_for, text
from .doc import collapse

TYPE_KINDS = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
    "record_declaration": "record",
    "annotation_type_declaration": "annotation",
}


def _modifiers(node: tree_sitter.Node, src: bytes) -> set[str]:
    for child in node.children:
        if child.type == "modifiers":
            words = set()
            for m in child.children:
                if m.type in ("marker_annotation", "annotation"):
                    continue
                words.update(text(m, src).split())
            return words
    return set()


def _is_public(node, src, in_interface: bool, include_private: bool) -> bool:
    mods = _modifiers(node, src)
    if include_private:
        return True
    if "public" in mods:
        return True
    # Interface members are implicitly public unless marked private.
    return in_interface and "private" not in mods and "protected" not in mods


# Methods every object has; listing them adds noise, not reuse value.
OBJECT_METHODS = {"equals", "hashCode", "toString"}
_ACCESSOR = re.compile(r"(get|set|is)[A-Z]")


def _params(params: tree_sitter.Node | None, src: bytes) -> str:
    """Parameter list without annotations or modifiers, e.g. ``(String name, int n)``."""
    parts = []
    if params is not None:
        for p in params.named_children:
            if p.type in ("formal_parameter", "spread_parameter", "receiver_parameter"):
                pieces = [text(c, src) for c in p.children if c.type != "modifiers"]
                parts.append(collapse(" ".join(pieces), 80))
    return f"({', '.join(parts)})"


def _is_noise(name: str, summary: str | None) -> bool:
    """Undocumented accessors and Object overrides are skipped."""
    if summary:
        return False
    return name in OBJECT_METHODS or bool(_ACCESSOR.match(name))


def _method_signature(node: tree_sitter.Node, src: bytes) -> tuple[str, str]:
    name = text(node.child_by_field_name("name"), src)
    sig = name + _params(node.child_by_field_name("parameters"), src)
    tparams = node.child_by_field_name("type_parameters")
    if tparams is not None:
        sig = collapse(text(tparams, src), 60) + " " + sig
    rtype = node.child_by_field_name("type")
    if rtype is not None:
        sig += ": " + collapse(text(rtype, src), 60)
    return name, collapse(sig, 200)


def _record_signature(node: tree_sitter.Node, src: bytes) -> str | None:
    params = node.child_by_field_name("parameters")
    if params is None:
        return None
    return collapse(_params(params, src), 200)


def _add_member(sym: Symbol, node: tree_sitter.Node, src: bytes) -> None:
    name, sig = _method_signature(node, src)
    summary = doc_summary(node, src)
    if not _is_noise(name, summary):
        sym.members.append(Member(name, sig, summary, line_of(node.child_by_field_name("name") or node)))


def _walk_type(node, src, path, package, outer, in_interface, include_private, out):
    kind = TYPE_KINDS[node.type]
    if not _is_public(node, src, in_interface, include_private):
        return
    name = text(node.child_by_field_name("name"), src)
    full = f"{outer}.{name}" if outer else name
    sym = Symbol(
        kind=kind,
        name=full,
        path=path,
        line=line_of(node.child_by_field_name("name") or node),
        summary=doc_summary(node, src),
        module=package or "(default package)",
        language="java",
        signature=_record_signature(node, src) if kind == "record" else None,
    )
    out.append(sym)
    body = node.child_by_field_name("body")
    if body is None:
        return
    member_in_interface = kind in ("interface", "annotation")
    for child in body.named_children:
        if child.type == "method_declaration":
            if _is_public(child, src, member_in_interface, include_private):
                _add_member(sym, child, src)
        elif child.type in TYPE_KINDS:
            _walk_type(child, src, path, package, full, member_in_interface, include_private, out)
        elif child.type == "enum_body_declarations":
            for sub in child.named_children:
                if sub.type == "method_declaration" and _is_public(sub, src, False, include_private):
                    _add_member(sym, sub, src)
                elif sub.type in TYPE_KINDS:
                    _walk_type(sub, src, path, package, full, False, include_private, out)


def extract(src: bytes, path: str, include_private: bool = False) -> FileResult:
    tree = parser_for("java").parse(src)
    root = tree.root_node
    package = ""
    package_node = None
    for child in root.named_children:
        if child.type == "package_declaration":
            package_node = child
            for c in child.named_children:
                if c.type in ("scoped_identifier", "identifier"):
                    package = text(c, src)
            break
    result = FileResult()
    if path.endswith("package-info.java") and package_node is not None:
        desc = doc_summary(package_node, src)
        if desc:
            result.module_description = (package, desc)
        return result
    symbols: list[Symbol] = []
    for child in root.named_children:
        if child.type in TYPE_KINDS:
            _walk_type(child, src, path, package, "", False, include_private, symbols)
    result.symbols = symbols
    return result
