"""Deterministic ordered choice combinator."""

from __future__ import annotations

from special_parser.combinators.base import EvalContext, ParseResult, ParserError, child, fail, register
from special_parser.spec.parser_spec import ParserSpec


@register("Choice")
def parse_choice(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                 path: str, depth: int) -> ParseResult:
    """Try alternatives in declaration order and return the first successful parse."""
    if not spec.children:
        raise fail("INVALID_CHILD_COUNT", "Choice requires at least one alternative",
                   path=path, offset=offset)
    failures: list[dict[str, object]] = []
    for index in range(len(spec.children)):
        try:
            return child(spec, index, data, offset, context, path, depth)
        except ParserError as error:
            failures.append({"alternative": index, "code": error.code, "context": error.context})
    raise fail("NO_CHOICE_MATCH", "No Choice alternative matched", path=path, offset=offset,
               failures=failures)
