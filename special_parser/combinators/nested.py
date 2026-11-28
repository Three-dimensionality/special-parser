"""Sequential nested structure parsing."""

from __future__ import annotations

from typing import Any

from special_parser.combinators.base import EvalContext, ParseResult, child, register
from special_parser.spec.parser_spec import ParserSpec


@register("Nested")
def parse_nested(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                 path: str, depth: int) -> ParseResult:
    """Parse child expressions sequentially."""
    values: list[Any] = []
    fields: dict[str, Any] = {}
    cursor = offset
    for index in range(len(spec.children)):
        parsed = child(spec, index, data, cursor, context, path, depth)
        values.append(parsed.value)
        fields.update(parsed.fields)
        cursor = parsed.end
    return ParseResult(values, offset, cursor, fields)
