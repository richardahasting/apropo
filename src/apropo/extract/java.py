"""Java extractor: public types and their public members, with Javadoc summaries.

Rules (see SPEC.md, "Summary extraction rules" and the doc-comment notes):

* A type or member is cataloged if it is public or protected
  (``INCLUDED_VISIBILITY``) and every type enclosing it is cataloged too.
  Protected counts because base-class helpers are exactly what a subclass
  should reuse.
* Interface and annotation members are implicitly public unless marked
  ``private``. Types nested in an interface are implicitly public.
* The doc comment is the ``/** ... */`` block comment that is the declaration's
  immediate previous sibling. Annotations live inside the declaration's
  ``modifiers`` node, so they never come between the two. A ``//`` or ``/* */``
  comment in that position means "no doc comment".
* Undocumented boilerplate is trimmed: getters (``getX()``/``isX()``),
  setters (``setX(v)``), constructors, and ``@Override`` methods are kept
  only if they have a doc comment. A documented one was worth explaining, so
  it stays. An override's contract is documented where it is declared, which
  the map already has, and javadoc inherits it.
* A record's components go on the type's ``signature`` line, not into
  members. Generic types show their type parameters there too.
* Bodies of methods are never entered: local and anonymous classes are not API.
"""

from __future__ import annotations

import re

from tree_sitter import Node

from apropo.model import Member, TypeEntry
from apropo.summary import summarize

# Which explicit visibilities count as API. Package-private (no modifier) and
# private never do. Protected is included by decision (2026-12-10).
INCLUDED_VISIBILITY = frozenset({"public", "protected"})

_GETTER = re.compile(r"^(get|is)[A-Z0-9_]")
_SETTER = re.compile(r"^set[A-Z0-9_]")

DEFAULT_PACKAGE = "(default package)"

_TYPE_KINDS = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
    "record_declaration": "record",
    "annotation_type_declaration": "annotation",
}
# Body node types whose members are implicitly public.
_IMPLICITLY_PUBLIC_BODIES = frozenset({"interface_body", "annotation_type_body"})


def extract_java(root: Node, rel_path: str) -> list[TypeEntry]:
    """Return the cataloged types declared in one parsed Java file."""
    package = DEFAULT_PACKAGE
    entries: list[TypeEntry] = []
    for child in root.named_children:
        if child.type == "package_declaration":
            package = _package_name(child)
        elif child.type in _TYPE_KINDS and _visibility(child) in INCLUDED_VISIBILITY:
            _collect_type(child, rel_path, package, prefix="", out=entries)
    return entries


def _collect_type(node: Node, rel_path: str, package: str, prefix: str, out: list[TypeEntry]) -> None:
    """Add ``node`` and its cataloged nested types to ``out``."""
    simple_name = _text(node.child_by_field_name("name"))
    name = prefix + simple_name
    entry = TypeEntry(
        name=name,
        kind=_TYPE_KINDS[node.type],
        path=rel_path,
        line=_line(node),
        module=package,
        summary=summarize(_doc_comment(node)),
        signature=_type_signature(node, simple_name),
    )
    out.append(entry)

    body = node.child_by_field_name("body")
    if body is None:
        return
    implicitly_public = body.type in _IMPLICITLY_PUBLIC_BODIES
    for member in _body_members(body):
        if not _is_included(member, implicitly_public):
            continue
        if member.type in _TYPE_KINDS:
            _collect_type(member, rel_path, package, prefix=name + ".", out=out)
        elif member.type in ("method_declaration", "constructor_declaration",
                             "annotation_type_element_declaration"):
            summary = summarize(_doc_comment(member))
            if summary is None and _is_boilerplate(member):
                continue
            entry.members.append(
                Member(
                    name=_text(member.child_by_field_name("name")),
                    signature=_signature(member),
                    line=_line(member),
                    summary=summary,
                )
            )


def _is_boilerplate(member: Node) -> bool:
    """Constructors, overrides, no-arg getters, and one-arg setters: noise unless documented."""
    if member.type == "constructor_declaration":
        return True
    if member.type != "method_declaration":
        return False
    if _is_override(member):
        return True
    name = _text(member.child_by_field_name("name"))
    params = member.child_by_field_name("parameters")
    arity = len([p for p in params.named_children if p.type != "receiver_parameter"]) if params else 0
    return (arity == 0 and bool(_GETTER.match(name))) or (arity == 1 and bool(_SETTER.match(name)))


def _type_signature(node: Node, simple_name: str) -> str | None:
    """``Point(double x, double y)`` for records, ``Cache<K, V>`` for generic types, else None."""
    type_params = node.child_by_field_name("type_parameters")
    sig = simple_name + (_text(type_params) if type_params is not None else "")
    if node.type == "record_declaration":
        sig += f"({_parameters(node.child_by_field_name('parameters'))})"
    return sig if sig != simple_name else None


def _body_members(body: Node) -> list[Node]:
    """Declarations directly inside a type body. Enum bodies keep theirs one level down."""
    members = []
    for child in body.named_children:
        if child.type == "enum_body_declarations":
            members.extend(child.named_children)
        else:
            members.append(child)
    return members


def _is_included(member: Node, implicitly_public: bool) -> bool:
    visibility = _visibility(member)
    if implicitly_public:
        return visibility != "private"
    return visibility in INCLUDED_VISIBILITY


def _is_override(node: Node) -> bool:
    """Annotated ``@Override`` (or ``@java.lang.Override``)."""
    for child in node.named_children:
        if child.type == "modifiers":
            return any(a.type == "marker_annotation" and _text(a) in ("@Override", "@java.lang.Override")
                       for a in child.named_children)
    return False


def _visibility(node: Node) -> str | None:
    """"public", "protected", "private", or None for package-private."""
    for child in node.named_children:
        if child.type == "modifiers":
            for mod in child.named_children:
                if mod.type == "visibility":
                    return _text(mod)
            return None
    return None


def _doc_comment(node: Node) -> str | None:
    """The Javadoc before ``node``, looking past ordinary comments.

    javac attaches the nearest preceding ``/** */`` across ``//`` and ``/* */``
    comments, and tool directives sit there (``// NOSONAR``, ``// CHECKSTYLE:OFF``).
    """
    prev = node.prev_sibling
    while prev is not None and prev.type in ("block_comment", "line_comment"):
        # Raw text, not _text(): the summary pipeline needs the line breaks to find
        # block-tag lines such as "@param".
        text = prev.text.decode("utf-8", errors="replace")
        if text.startswith("/**") and text != "/**/":
            return text
        prev = prev.prev_sibling
    return None


def _signature(node: Node) -> str:
    """Compact signature: ``<T> name(Type a, Type... b): Return``."""
    name = _text(node.child_by_field_name("name"))
    if node.type == "annotation_type_element_declaration":
        return f"{name}(): {_text(node.child_by_field_name('type'))}"
    params = _parameters(node.child_by_field_name("parameters"))
    sig = f"{name}({params})"
    type_params = node.child_by_field_name("type_parameters")
    if type_params is not None:
        sig = f"{_text(type_params)} {sig}"
    return_type = node.child_by_field_name("type")
    if return_type is not None:  # constructors have none
        sig = f"{sig}: {_text(return_type)}"
    return sig


def _parameters(params: Node | None) -> str:
    if params is None:
        return ""
    parts = []
    for p in params.named_children:
        type_text = _text(p.child_by_field_name("type"))
        if p.type == "formal_parameter":
            dims = p.child_by_field_name("dimensions")  # C-style "int a[]"
            suffix = _text(dims) if dims is not None else ""
            parts.append(f"{type_text}{suffix} {_text(p.child_by_field_name('name'))}")
        elif p.type == "spread_parameter":
            declarator = next(c for c in p.named_children if c.type == "variable_declarator")
            parts.append(f"{type_text}... {_text(declarator.child_by_field_name('name'))}")
        # receiver_parameter ("Foo this") is not part of the callable signature
    return ", ".join(parts)


def _package_name(node: Node) -> str:
    for child in node.named_children:
        if child.type in ("scoped_identifier", "identifier"):
            return _text(child)
    return DEFAULT_PACKAGE


def _line(node: Node) -> int:
    """1-based line of the declaration's name (not of its annotations)."""
    name = node.child_by_field_name("name")
    return (name or node).start_point[0] + 1


def _text(node: Node | None) -> str:
    """Node text with internal whitespace collapsed to single spaces."""
    if node is None:
        return ""
    return " ".join(node.text.decode("utf-8", errors="replace").split())
