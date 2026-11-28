"""Optional combinator."""

from __future__ import annotations

from special_parser.combinators.base import EvalContext, ParseResult, child, register
from special_parser.spec.parser_spec import ParserSpec


@register("Optional")
def parse_optional(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                   path: str, depth: int) -> ParseResult:
    """Parse a single optional child, absent only at end-of-input by default."""
    from special_parser.combinators.base import fail

    if len(spec.children) != 1:
        raise fail("INVALID_CHILD_COUNT", "Optional requires exactly one child", path=path, offset=offset)
    if offset == len(data):
        return ParseResult(None, offset, offset, {"present": False})
    parsed = child(spec, 0, data, offset, context, path, depth)
    return ParseResult(parsed.value, offset, parsed.end, {"present": True, **parsed.fields})
