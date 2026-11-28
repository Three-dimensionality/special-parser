"""Safe, serializable description of a parser expression tree."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar


class SpecError(ValueError):
    """Raised when a parser specification has an invalid shape."""

    def __init__(self, message: str, *, code: str = "INVALID_SPEC", context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.context = context or {}


@dataclass(slots=True)
class ParserSpec:
    """A restricted parser expression; it never contains executable code."""

    kind: str
    params: dict[str, Any] = field(default_factory=dict)
    children: list["ParserSpec"] = field(default_factory=list)
    version: int = 1
    parent_version: int | None = None

    SUPPORTED_KINDS: ClassVar[frozenset[str]] = frozenset({
        "Bytes", "Integer", "FixedRecord", "LengthPrefixed", "TLV",
        "Delimited", "Nested", "BitField", "Checksum", "Repeat",
        "Optional", "Choice",
    })

    def __post_init__(self) -> None:
        """Validate this node and its descendants."""
        self.validate()

    def validate(self, *, max_depth: int = 64) -> None:
        """Reject unknown nodes, malformed children, and excessive nesting."""
        def visit(node: ParserSpec, depth: int) -> None:
            if depth > max_depth:
                raise SpecError("ParserSpec nesting limit exceeded", code="SPEC_DEPTH_LIMIT")
            if not isinstance(node.kind, str):
                raise SpecError("kind must be a string")
            if node.kind not in self.SUPPORTED_KINDS:
                raise SpecError("Unknown parser kind", context={"kind": node.kind})
            if not isinstance(node.params, dict) or not isinstance(node.children, list):
                raise SpecError("params must be an object and children must be a list")
            if node.version < 1:
                raise SpecError("version must be positive")
            for child in node.children:
                if not isinstance(child, ParserSpec):
                    raise SpecError("Every child must be a ParserSpec")
                visit(child, depth + 1)

        visit(self, 1)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this specification as JSON-compatible data."""
        return {
            "kind": self.kind,
            "params": self.params,
            "children": [child.to_dict() for child in self.children],
            "version": self.version,
            "parent_version": self.parent_version,
        }

    @classmethod
    def from_dict(cls, value: Any, *, max_depth: int = 64) -> "ParserSpec":
        """Build a specification from untrusted JSON-compatible data."""
        def build(item: Any, depth: int) -> ParserSpec:
            if depth > max_depth:
                raise SpecError("ParserSpec nesting limit exceeded", code="SPEC_DEPTH_LIMIT")
            if not isinstance(item, dict):
                raise SpecError("Each parser node must be an object")
            required = {"kind"}
            if not required.issubset(item):
                raise SpecError("Parser node requires a kind")
            children = item.get("children", [])
            if not isinstance(children, list):
                raise SpecError("children must be a list")
            params = item.get("params", {})
            if not isinstance(params, dict):
                raise SpecError("params must be an object")
            version = item.get("version", 1)
            parent_version = item.get("parent_version")
            if not isinstance(version, int) or (parent_version is not None and not isinstance(parent_version, int)):
                raise SpecError("version values must be integers")
            return cls(
                kind=item["kind"],
                params=params,
                children=[build(child, depth + 1) for child in children],
                version=version,
                parent_version=parent_version,
            )

        return build(value, 1)
