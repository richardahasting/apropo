"""Extract exported functions, components, classes, and types from TypeScript."""

from __future__ import annotations

import posixpath

import tree_sitter

from ..model import FileResult, Member, Symbol
from .common import doc_summary, line_of, parser_for, text
from .doc import collapse

FUNCTION_VALUES = {"arrow_function", "function_expression", "function"}


def _signature(name: str, fn: tree_sitter.Node, src: bytes) -> str:
    params = fn.child_by_field_name("parameters")
    if params is None:
        # Single bare parameter arrow: x => ...
        single = fn.child_by_field_name("parameter")
        ptxt = f"({text(single, src)})" if single is not None else "()"
    else:
        ptxt = collapse(text(params, src), 120)
    sig = f"{name}{ptxt}"
    tparams = fn.child_by_field_name("type_parameters")
    if tparams is not None:
        sig = f"{name}{collapse(text(tparams, src), 60)}{ptxt}"
    rtype = fn.child_by_field_name("return_type")
    if rtype is not None:
        sig += ": " + collapse(text(rtype, src).lstrip(":").strip(), 60)
    return collapse(sig, 200)


def _function_kind(name: str, path: str) -> str:
    # React convention: capitalized functions in .tsx/.jsx files are components.
    if name[:1].isupper() and path.endswith((".tsx", ".jsx")):
        return "component"
    return "function"


def _class_members(body, src, include_private) -> list[Member]:
    members = []
    for child in body.named_children:
        if child.type not in ("method_definition", "abstract_method_signature", "method_signature"):
            continue
        name_node = child.child_by_field_name("name")
        name = text(name_node, src)
        if name == "constructor" or name.startswith("#"):
            continue
        access = [c for c in child.children if c.type == "accessibility_modifier"]
        if access and text(access[0], src) in ("private", "protected") and not include_private:
            continue
        members.append(Member(name, _signature(name, child, src), doc_summary(child, src), line_of(child)))
    return members


def _declarations(decl, anchor, src, path, module, include_private, out):
    """Turn one exported declaration into symbols. ``anchor`` carries the doc comment."""
    summary = doc_summary(anchor, src)
    t = decl.type
    if t in ("function_declaration", "generator_function_declaration", "function_signature"):
        name = text(decl.child_by_field_name("name"), src)
        out.append(Symbol(_function_kind(name, path), name, path, line_of(anchor), summary, module,
                          "typescript", _signature(name, decl, src)))
    elif t in ("class_declaration", "abstract_class_declaration"):
        name = text(decl.child_by_field_name("name"), src)
        sym = Symbol("class", name, path, line_of(anchor), summary, module, "typescript")
        body = decl.child_by_field_name("body")
        if body is not None:
            sym.members = _class_members(body, src, include_private)
        out.append(sym)
    elif t == "interface_declaration":
        name = text(decl.child_by_field_name("name"), src)
        out.append(Symbol("interface", name, path, line_of(anchor), summary, module, "typescript"))
    elif t == "type_alias_declaration":
        name = text(decl.child_by_field_name("name"), src)
        out.append(Symbol("type", name, path, line_of(anchor), summary, module, "typescript"))
    elif t == "enum_declaration":
        name = text(decl.child_by_field_name("name"), src)
        out.append(Symbol("enum", name, path, line_of(anchor), summary, module, "typescript"))
    elif t in ("lexical_declaration", "variable_declaration"):
        for vd in decl.named_children:
            if vd.type != "variable_declarator":
                continue
            name_node = vd.child_by_field_name("name")
            if name_node is None or name_node.type != "identifier":
                continue  # destructuring exports are skipped
            name = text(name_node, src)
            value = vd.child_by_field_name("value")
            if value is not None and value.type in FUNCTION_VALUES:
                out.append(Symbol(_function_kind(name, path), name, path, line_of(anchor), summary,
                                  module, "typescript", _signature(name, value, src)))
            else:
                out.append(Symbol("const", name, path, line_of(anchor), summary, module, "typescript"))


def extract(src: bytes, path: str, include_private: bool = False) -> FileResult:
    grammar = "tsx" if path.endswith((".tsx", ".jsx")) else "typescript"
    root = parser_for(grammar).parse(src).root_node
    module = posixpath.dirname(path) or "."
    symbols: list[Symbol] = []
    for child in root.named_children:
        if child.type == "export_statement":
            decl = child.child_by_field_name("declaration")
            if decl is not None:
                _declarations(decl, child, src, path, module, include_private, symbols)
        elif include_private and child.type in (
            "function_declaration", "class_declaration", "abstract_class_declaration",
            "interface_declaration", "type_alias_declaration", "enum_declaration", "lexical_declaration",
        ):
            _declarations(child, child, src, path, module, include_private, symbols)
    return FileResult(symbols=symbols)
