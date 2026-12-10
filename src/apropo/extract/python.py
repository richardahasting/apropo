"""Python extractor.

Rules:

* **Public** means the name has no leading underscore (so dunders such as
  ``__init__`` and ``__repr__`` are left out too). A module that defines
  ``__all__`` as a literal list or tuple of strings makes exactly those
  module-level names public.
* **Types:** classes, at module level and nested in public classes
  (``Outer.Inner``). The kind is ``enum`` for a class based on an ``Enum``
  type, ``protocol`` for one based on ``Protocol``, else ``class``. Base
  classes go on the type's signature line: ``CardStore(Store)``.
* **Functions:** each public module-level function is an entry of its own,
  kind ``function``, as in TypeScript.
* **Members:** a class's public methods. An undocumented ``@property`` is
  boilerplate (a getter) and is trimmed; ``@x.setter`` and ``@x.deleter`` are
  always left out. Overloads (``@overload`` stubs, or a name defined twice)
  collapse into one entry, summarized by the first that has a docstring.
* **Only direct definitions count:** the module's top level and class bodies.
  Code under ``if``/``try`` at module level and functions inside functions are
  not API.
* **Summary:** the docstring's first paragraph, through the shared summary
  rules (first sentence, capped). reST roles are flattened
  (``:class:`~pkg.Foo``` -> ``Foo``) and ````code```` becomes ```code```.
"""

from __future__ import annotations

import inspect
import re
from pathlib import PurePosixPath

from tree_sitter import Node

from apropo.model import Member, TypeEntry
from apropo.summary import cap, first_sentence

_ENUM_BASES = {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"}
_PROTOCOL_BASES = {"Protocol"}
_ROLE = re.compile(r":(?:[\w-]+:)+`~?([^`<]*?)(?:\s*<[^>]*>)?`")  # :class:`~a.B` and :ref:`text <target>`
_LITERAL = re.compile(r"``([^`]+)``")
_WHITESPACE = re.compile(r"\s+")


def extract_python(root: Node, rel_path: str) -> list[TypeEntry]:
    """Return the cataloged classes and functions defined in one parsed Python file."""
    module = str(PurePosixPath(rel_path).parent)
    if module == ".":
        module = "(root)"
    exported = _dunder_all(root)

    def public(name: str) -> bool:
        return name in exported if exported is not None else not name.startswith("_")

    out: list[TypeEntry] = []
    seen_functions: dict[str, TypeEntry] = {}
    for node in root.named_children:
        definition = _definition(node)
        if definition is None:
            continue
        name = _text(definition.child_by_field_name("name"))
        if not public(name):
            continue
        if definition.type == "class_definition":
            _collect_class(definition, rel_path, module, prefix="", out=out)
        else:
            entry = TypeEntry(name=name, kind="function", path=rel_path, line=_line(definition), module=module,
                              summary=_summary(definition), signature=_signature(name, definition))
            earlier = seen_functions.get(name)
            if earlier is None:
                seen_functions[name] = entry
                out.append(entry)
            elif earlier.summary is None:  # an overload: keep the first, take a docstring from a later one
                earlier.summary = entry.summary
    return out


def _collect_class(node: Node, rel_path: str, module: str, prefix: str, out: list[TypeEntry]) -> None:
    simple = _text(node.child_by_field_name("name"))
    name = prefix + simple
    bases = [b for b in _bases(node)]
    entry = TypeEntry(
        name=name,
        kind=_kind(bases),
        path=rel_path,
        line=_line(node),
        module=module,
        summary=_summary(node),
        signature=f"{simple}({', '.join(bases)})" if bases else None,
    )
    out.append(entry)
    members: dict[str, Member] = {}
    body = node.child_by_field_name("body")
    for child in body.named_children if body is not None else []:
        definition = _definition(child)
        if definition is None:
            continue
        member_name = _text(definition.child_by_field_name("name"))
        if member_name.startswith("_"):
            continue
        if definition.type == "class_definition":
            _collect_class(definition, rel_path, module, prefix=name + ".", out=out)
            continue
        decorators = _decorators(child)
        if any(d.endswith((".setter", ".deleter")) for d in decorators):
            continue
        summary = _summary(definition)
        if summary is None and ("property" in decorators or "functools.cached_property" in decorators
                                or "cached_property" in decorators):
            continue  # an undocumented getter
        if member_name in members:  # an overload
            if members[member_name].summary is None:
                members[member_name].summary = summary
            continue
        members[member_name] = Member(name=member_name, signature=_signature(member_name, definition, method=True),
                                      line=_line(definition), summary=summary)
    entry.members = list(members.values())


def _definition(node: Node) -> Node | None:
    """The class or function a module/class-body statement defines, looking through decorators."""
    if node.type == "decorated_definition":
        node = node.child_by_field_name("definition")
    if node is not None and node.type in ("class_definition", "function_definition"):
        return node
    return None


def _decorators(node: Node) -> list[str]:
    """Decorator names, without ``@`` or call arguments: ``@functools.cache`` -> ``functools.cache``."""
    if node.type != "decorated_definition":
        return []
    names = []
    for child in node.named_children:
        if child.type == "decorator":
            names.append(_text(child).lstrip("@").split("(")[0].strip())
    return names


def _bases(node: Node) -> list[str]:
    arguments = node.child_by_field_name("superclasses")
    if arguments is None:
        return []
    return [_text(a) for a in arguments.named_children if a.type != "keyword_argument"]


def _kind(bases: list[str]) -> str:
    simple = {b.split("[")[0].rsplit(".", 1)[-1] for b in bases}
    if simple & _ENUM_BASES:
        return "enum"
    if simple & _PROTOCOL_BASES:
        return "protocol"
    return "class"


def _signature(name: str, function: Node, method: bool = False) -> str:
    """``name(a: int, b: str = "x") -> list[int]``, without a method's ``self`` or ``cls``."""
    params = function.child_by_field_name("parameters")
    parts = [_text(p) for p in params.named_children] if params is not None else []
    if method and parts and parts[0] in ("self", "cls"):
        parts = parts[1:]
    sig = f"{name}({', '.join(parts)})"
    returns = function.child_by_field_name("return_type")
    return sig + (f" -> {_text(returns)}" if returns is not None else "")


def _summary(definition: Node) -> str | None:
    body = definition.child_by_field_name("body")
    first = body.named_children[0] if body is not None and body.named_children else None
    if first is None:
        return None
    if first.type == "expression_statement" and first.named_children and first.named_children[0].type == "string":
        first = first.named_children[0]  # a docstring the grammar didn't label as one
    elif first.type == "docstring":
        first = first.named_children[0] if first.named_children and first.named_children[0].type == "string" else first
    else:
        return None
    return summarize_docstring(_string_body(first))


def summarize_docstring(text: str | None) -> str | None:
    """A docstring's summary: its first paragraph, first sentence, capped."""
    if not text:
        return None
    paragraph = inspect.cleandoc(text).split("\n\n", 1)[0]
    paragraph = _ROLE.sub(lambda m: m.group(1).strip().rsplit(".", 1)[-1] if "~" in m.group(0) else m.group(1).strip(),
                          paragraph)
    paragraph = _LITERAL.sub(r"`\1`", paragraph)
    paragraph = _WHITESPACE.sub(" ", paragraph).strip()
    return cap(first_sentence(paragraph)) if paragraph else None


def _string_body(node: Node) -> str:
    """The text between a string literal's quotes (a docstring has no interpolation)."""
    return "".join(c.text.decode("utf-8", errors="replace") for c in node.named_children
                   if c.type in ("string_content", "escape_sequence"))


def _dunder_all(root: Node) -> set[str] | None:
    """The names in a literal module-level ``__all__``, or None if there isn't one."""
    for node in root.named_children:
        statement = node.named_children[0] if node.type == "expression_statement" and node.named_children else node
        if statement.type != "assignment":
            continue
        left, right = statement.child_by_field_name("left"), statement.child_by_field_name("right")
        if left is None or _text(left) != "__all__" or right is None or right.type not in ("list", "tuple"):
            continue
        names = {_string_body(s) for s in right.named_children if s.type == "string"}
        return names
    return None


def _line(node: Node) -> int:
    return node.start_point[0] + 1


def _text(node: Node | None) -> str:
    if node is None:
        return ""
    return " ".join(node.text.decode("utf-8", errors="replace").split())
