"""Bounded repetition combinator."""

from __future__ import annotations

from typing import Any

from special_parser.combinators.base import EvalContext, ParseResult, child, fail, register
from special_parser.spec.parser_spec import ParserSpec


@register("Repeat")
def parse_repeat(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                 path: str, depth: int) -> ParseResult:
    """Repeat one child a fixed number of times or until end of input."""
    if len(spec.children) != 1:
        raise fail("INVALID_CHILD_COUNT", "Repeat requires exactly one child", path=path, offset=offset)
    count = spec.params.get("count")
    minimum = spec.params.get("minimum", 0)
    maximum = spec.params.get("maximum", context.max_iterations)
    if count is not None and (not isinstance(count, int) or count < 0):
        raise fail("INVALID_COUNT", "Repeat count must be non-negative", path=path, offset=offset)
    if not isinstance(minimum, int) or minimum < 0 or not isinstance(maximum, int) or maximum < minimum:
        raise fail("INVALID_COUNT", "Repeat bounds are invalid", path=path, offset=offset)
    values: list[Any] = []
    cursor = offset
    target = count if count is not None else maximum
    while len(values) < target and (count is not None or cursor < len(data)):
        context.tick(path=path, offset=cursor)
        parsed = child(spec, 0, data, cursor, context, path, depth)
        if parsed.end <= cursor:
            raise fail("NO_PROGRESS", "Repeated child did not consume input", path=path, offset=cursor)
        values.append(parsed.value)
        cursor = parsed.end
    if len(values) < minimum or (count is not None and len(values) != count):
        raise fail("REPEAT_COUNT_MISMATCH", "Repeat did not satisfy its count bounds",
                   path=path, offset=cursor, expected=count, actual=len(values), minimum=minimum)
    if count is None and cursor < len(data) and len(values) >= maximum:
        raise fail("ITERATION_LIMIT", "Repeat maximum reached with input remaining",
                   path=path, offset=cursor, maximum=maximum)
    return ParseResult(values, offset, cursor, {"items": values})
