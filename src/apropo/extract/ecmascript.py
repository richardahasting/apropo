"""TypeScript and JavaScript extractor (ES modules).

tree-sitter's TypeScript grammar extends its JavaScript one, so one walker
serves both: JavaScript files simply never contain the TypeScript-only nodes.

What counts as public API:

* Module level: declarations that are exported, either inline
  (``export class X``) or by an export clause (``export { x }``,
  ``export default x``). Re-exports from other files (``export { x } from``)
  are skipped: they are cataloged where they are defined.
* Classes, interfaces, type aliases, and enums become types. Functions become
  entries of their own (kind ``function``): in React and Node code the
  exported functions, components, and hooks are the main reusable units.
* An exported ``const`` counts when its value is a function or arrow
  function, or a call wrapping one (``React.memo(function X ...)``,
  ``forwardRef(...)``).
* An exported ``const`` holding an object literal with at least one function
  member becomes an entry of kind ``object`` whose members are those
  functions: API clients (``export const cardApi = { get: (id) => ... }``)
  are the main reusable surface of many web apps. Getter/setter trimming does
  not apply to them: ``getAll`` there is an operation, not a field accessor.
  Other constants (data tables, config) are not cataloged.
* Class members: methods (including ``protected`` and ``static``), minus
  ``private``, ``#private``, and ``_underscored`` names. Interface members:
  method signatures. Properties are not cataloged.
* A doc comment tagged ``@private`` or ``@internal`` hides the item.
* Undocumented boilerplate is trimmed, as in Java: constructors,
  ``get``/``set`` accessors, ``getX()``, and ``setX(v)`` are kept only if documented.
* Overloads collapse into one entry, summarized by the first doc comment.
* A function wrapped in a call with no doc comment takes its summary from the
  call's longest string argument that has a function argument after it:
  ``tool("Lists the boards.", schema, (c) => ...)``.

Doc comments: the ``/** ... */`` comment immediately before the declaration,
or before its ``export_statement`` when the declaration is wrapped in one
(the comment precedes the export, not the declaration inside it). Ordinary
comments in between, such as lint directives, are looked past, as TypeScript does.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from tree_sitter import Node

from apropo.model import Member, TypeEntry
from apropo.summary import summarize

_CLASS_KINDS = {
    "class_declaration": "class",
    "abstract_class_declaration": "class",
    "class": "class",  # anonymous class in `export default class {}`
    "interface_declaration": "interface",
    "type_alias_declaration": "type",
    "enum_declaration": "enum",
}
_FUNCTION_NODES = frozenset({"function_declaration", "generator_function_declaration", "function_signature"})
_FUNCTION_VALUES = frozenset({"arrow_function", "function_expression", "function", "generator_function"})
_MEMBER_NODES = frozenset({"method_definition", "abstract_method_signature", "method_signature"})
_HIDDEN_TAG = re.compile(r"@(private|internal)\b")
_PARAM_MODIFIERS = re.compile(r"^(?:(?:public|private|protected|readonly|override)\s+)+")
_GETTER = re.compile(r"^(get|is)[A-Z0-9_]")
_SETTER = re.compile(r"^set[A-Z0-9_]")


def extract_ecmascript(root: Node, rel_path: str) -> list[TypeEntry]:
    """Return the cataloged types and functions declared in one parsed TS/JS file."""
    module = str(PurePosixPath(rel_path).parent)
    if module == ".":
        module = "(root)"
    stem = PurePosixPath(rel_path).name.split(".")[0]

    exported_names = _export_clause_names(root)
    found: dict[str, TypeEntry] = {}  # by name, so overloads merge
    for child in root.named_children:
        if child.type == "export_statement":
            if child.child_by_field_name("source") is not None:
                continue  # re-export from another file
            declaration = child.child_by_field_name("declaration") or _default_value(child)
            if declaration is not None:
                _collect(declaration, child, rel_path, module, stem, found)
        elif _declared_name(child) & exported_names:
            _collect(child, child, rel_path, module, stem, found)
    return list(found.values())


def _collect(decl: Node, anchor: Node, rel_path: str, module: str, stem: str,
             found: dict[str, TypeEntry]) -> None:
    """Turn one exported declaration into entries. ``anchor`` is where its doc comment sits."""
    raw_doc = _doc_comment(anchor) or (_doc_comment(decl) if decl is not anchor else None)
    if raw_doc and _HIDDEN_TAG.search(raw_doc):
        return

    if decl.type in _CLASS_KINDS:
        name = _name(decl) or stem
        entry = TypeEntry(
            name=name,
            kind=_CLASS_KINDS[decl.type],
            path=rel_path,
            line=_line(decl),
            module=module,
            summary=summarize(raw_doc),
            signature=_type_signature(decl, name),
        )
        if decl.type != "type_alias_declaration" and decl.type != "enum_declaration":
            entry.members = _members(decl.child_by_field_name("body"))
        _add(found, entry)
    elif decl.type in _FUNCTION_NODES or decl.type in _FUNCTION_VALUES:
        name = _name(decl) or stem
        _add(found, _function_entry(name, decl, decl, raw_doc, rel_path, module))
    elif decl.type in ("lexical_declaration", "variable_declaration"):
        for declarator in decl.named_children:
            if declarator.type != "variable_declarator":
                continue
            value = _unwrap(declarator.child_by_field_name("value"))
            name = _text(declarator.child_by_field_name("name"))
            function = _function_value(value)
            if function is not None:
                if summarize(raw_doc) is None and value.type == "call_expression":
                    raw_doc = _wrapper_description(value)
                _add(found, _function_entry(name, function, declarator, raw_doc, rel_path, module))
            elif value is not None and value.type == "object":
                object_members = _object_members(value)
                if object_members:
                    _add(found, TypeEntry(name=name, kind="object", path=rel_path, line=_line(declarator),
                                          module=module, summary=summarize(raw_doc), members=object_members))


def _add(found: dict[str, TypeEntry], entry: TypeEntry) -> None:
    """Keep the first entry per name (overloads), but take a summary from a later one if needed."""
    existing = found.get(entry.name)
    if existing is None:
        found[entry.name] = entry
    elif existing.summary is None and entry.summary is not None:
        existing.summary = entry.summary


def _function_entry(name: str, function: Node, at: Node, raw_doc: str | None,
                    rel_path: str, module: str) -> TypeEntry:
    return TypeEntry(
        name=name,
        kind="function",
        path=rel_path,
        line=at.start_point[0] + 1 if at.child_by_field_name("name") is None else _line(at),
        module=module,
        summary=summarize(raw_doc),
        signature=_callable_signature(name, function),
    )


def _function_value(value: Node | None) -> Node | None:
    """The function a const holds: directly, or as the argument of a wrapper call."""
    if value is None:
        return None
    if value.type in _FUNCTION_VALUES:
        return value
    if value.type == "call_expression":
        arguments = value.child_by_field_name("arguments")
        for arg in arguments.named_children if arguments is not None else []:
            if arg.type in _FUNCTION_VALUES:
                return arg
    return None


def _unwrap(value: Node | None) -> Node | None:
    """Look through ``x as const``, ``x satisfies T``, and parentheses."""
    while value is not None and value.type in ("as_expression", "satisfies_expression", "parenthesized_expression"):
        value = value.named_children[0] if value.named_children else None
    return value


def _object_members(obj: Node) -> list[Member]:
    """Function-valued members of an object literal: ``get(id) {}`` and ``get: (id) => ...``."""
    members: list[Member] = []
    for node in obj.named_children:
        if node.type == "method_definition":
            function, key = node, node.child_by_field_name("name")
        elif node.type == "pair":
            function = _function_value(_unwrap(node.child_by_field_name("value")))
            key = node.child_by_field_name("key")
        else:
            continue
        if function is None or key is None or key.type == "computed_property_name":
            continue
        name = _text(key).strip("'\"")
        raw_doc = _doc_comment(node)
        if name.startswith("_") or (raw_doc and _HIDDEN_TAG.search(raw_doc)):
            continue
        summary = summarize(raw_doc)
        value = _unwrap(node.child_by_field_name("value")) if node.type == "pair" else None
        if summary is None and value is not None and value.type == "call_expression":
            summary = summarize(_wrapper_description(value))
        members.append(Member(name=name, signature=_callable_signature(name, function),
                              line=key.start_point[0] + 1, summary=summary))
    return members


_ESCAPES = {"\\n": "\n", "\\t": "\t", "\\r": "\r"}


def _wrapper_description(call: Node) -> str | None:
    """The description a wrapper call carries for the function it wraps, or None.

    For a member with no doc comment whose value is a call wrapping a function,
    such as toodoo's MCP tools::

        whoami: tool(
            "Return the Toodoo user that this API key authenticates as, including its kind " +
            "(HUMAN or AGENT).",
            {},
            (client) => client.whoami()),

    The returned text goes through the same ``summarize`` pipeline as a doc
    comment (first sentence, markup stripped), so return the whole string.

    Helpers: ``call.child_by_field_name("arguments").named_children`` are the
    arguments; a literal is a ``string`` node (``_text(node)`` includes the
    quotes) or ``template_string``; ``"a" + "b"`` is a ``binary_expression``
    with ``left``/``right`` fields and its operator in ``child_by_field_name("operator")``.
    ``_FUNCTION_VALUES`` holds the node types that are functions.
    """
    # Rule (Richard, 2026-12-10): the longest string argument that has a
    # function argument after it. "Longest" passes over a short name such as
    # tool("whoami", "Return the user...", fn); "a function after it" keeps
    # t("some.i18n.key") and friends out.
    arguments = call.child_by_field_name("arguments")
    args = arguments.named_children if arguments is not None else []
    last_function = max((i for i, a in enumerate(args) if a.type in _FUNCTION_VALUES), default=-1)
    texts = [t for t in (_string_value(a) for a in args[:last_function]) if t]
    return max(texts, key=len, default=None)


def _string_value(node: Node) -> str | None:
    """The text of a string literal, a substitution-free template, or a ``+`` chain of them."""
    if node.type == "parenthesized_expression" and node.named_children:
        return _string_value(node.named_children[0])
    if node.type == "binary_expression":
        operator = node.child_by_field_name("operator")
        if operator is None or operator.type != "+":
            return None
        left = _string_value(node.child_by_field_name("left"))
        right = _string_value(node.child_by_field_name("right"))
        return left + right if left is not None and right is not None else None
    if node.type == "template_string":
        if any(c.type == "template_substitution" for c in node.named_children):
            return None  # built at run time: not a fixed description
        return _literal_body(node)
    if node.type == "string":
        return _literal_body(node)
    return None


def _literal_body(node: Node) -> str:
    """A literal's text without its quotes, with simple escapes resolved."""
    parts = []
    for child in node.named_children:
        text = child.text.decode("utf-8", errors="replace")  # raw: _text() trims, and "kind " + "(x" needs the space
        if child.type == "escape_sequence":
            text = _ESCAPES.get(text, text[1:])
        parts.append(text)
    return "".join(parts)


def _members(body: Node | None) -> list[Member]:
    members: dict[str, Member] = {}
    for node in body.named_children if body is not None else []:
        if node.type not in _MEMBER_NODES:
            continue
        name_node = node.child_by_field_name("name")
        name = _text(name_node)
        if (
            name_node is None
            or name_node.type == "private_property_identifier"
            or name.startswith("_")
            or _accessibility(node) == "private"
        ):
            continue
        raw_doc = _doc_comment(node)
        if raw_doc and _HIDDEN_TAG.search(raw_doc):
            continue
        summary = summarize(raw_doc)
        if summary is None and _is_boilerplate(node, name):
            continue
        if name in members:  # overload
            if members[name].summary is None:
                members[name].summary = summary
            continue
        members[name] = Member(name=name, signature=_callable_signature(name, node),
                               line=_line(node), summary=summary)
    return list(members.values())


def _is_boilerplate(node: Node, name: str) -> bool:
    if name == "constructor" or _keyword(node, "get", "set"):
        return True
    params = node.child_by_field_name("parameters")
    arity = len(params.named_children) if params is not None else 0
    return (arity == 0 and bool(_GETTER.match(name))) or (arity == 1 and bool(_SETTER.match(name)))


def _callable_signature(name: str, node: Node) -> str:
    """``name<T>(a: A, b?: B): R``; JavaScript has no types, so ``name(a, b)``."""
    prefix = _keyword(node, "get", "set")
    sig = f"{prefix} {name}" if prefix else name
    type_params = node.child_by_field_name("type_parameters")
    if type_params is not None:
        sig += _text(type_params)
    params = node.child_by_field_name("parameters")
    if params is None and node.type == "arrow_function":
        single = node.child_by_field_name("parameter")  # `x => ...`
        sig += f"({_text(single)})"
    else:
        sig += f"({', '.join(_parameter(p) for p in params.named_children) if params is not None else ''})"
    return_type = node.child_by_field_name("return_type")
    if return_type is not None:
        sig += _text(return_type)  # the type_annotation text already starts with ":"
    return sig


def _parameter(param: Node) -> str:
    """Parameter text without constructor-property modifiers (``private readonly api: Api``)."""
    return _PARAM_MODIFIERS.sub("", _text(param))


def _type_signature(decl: Node, name: str) -> str | None:
    type_params = decl.child_by_field_name("type_parameters")
    return f"{name}{_text(type_params)}" if type_params is not None else None


def _export_clause_names(root: Node) -> set[str]:
    """Local names exported by ``export { a, b as c }`` and ``export default a``."""
    names: set[str] = set()
    for child in root.named_children:
        if child.type != "export_statement" or child.child_by_field_name("source") is not None:
            continue
        for part in child.named_children:
            if part.type == "export_clause":
                for spec in part.named_children:
                    if spec.type == "export_specifier":
                        names.add(_text(spec.child_by_field_name("name")))
        value = child.child_by_field_name("value")
        if value is not None and value.type == "identifier":
            names.add(_text(value))
    return names


def _default_value(export: Node) -> Node | None:
    """``export default function () {}`` / ``export default class {}``: the anonymous value."""
    value = export.child_by_field_name("value")
    if value is not None and (value.type in _FUNCTION_VALUES or value.type in _CLASS_KINDS):
        return value
    return None


def _declared_name(node: Node) -> set[str]:
    """Names a top-level, non-exported declaration introduces."""
    if node.type in _CLASS_KINDS or node.type in _FUNCTION_NODES:
        name = _name(node)
        return {name} if name else set()
    if node.type in ("lexical_declaration", "variable_declaration"):
        return {
            _text(d.child_by_field_name("name"))
            for d in node.named_children
            if d.type == "variable_declarator"
        }
    return set()


def _accessibility(node: Node) -> str | None:
    for child in node.named_children:
        if child.type == "accessibility_modifier":
            return _text(child)
    return None


def _keyword(node: Node, *words: str) -> str | None:
    """An anonymous keyword child such as ``get``/``set``/``static``, if present."""
    for child in node.children:
        if not child.is_named and child.type in words:
            return child.type
    return None


def _doc_comment(node: Node) -> str | None:
    """The ``/** */`` comment before ``node``, looking past ordinary comments.

    TypeScript attaches a JSDoc across intervening ``//`` and ``/* */``
    comments, and lint directives sit exactly there
    (``// eslint-disable-next-line ...``, ``// @ts-expect-error``).
    """
    prev = node.prev_sibling
    while prev is not None and prev.type == "comment":
        text = prev.text.decode("utf-8", errors="replace")  # raw: keep line breaks
        if text.startswith("/**") and text != "/**/":
            return text
        prev = prev.prev_sibling
    return None


def _name(node: Node) -> str:
    return _text(node.child_by_field_name("name"))


def _line(node: Node) -> int:
    name = node.child_by_field_name("name")
    return (name or node).start_point[0] + 1


def _text(node: Node | None) -> str:
    if node is None:
        return ""
    return " ".join(node.text.decode("utf-8", errors="replace").split())
