"""Bounded execution of ParserSpec trees over sample bytes."""

from __future__ import annotations

from typing import Any

from special_parser.combinators.base import EvalContext, ParserError, parse_node, validate_tree
from special_parser.spec.parser_spec import ParserSpec

# Importing these modules registers the closed set of built-in handlers.
from special_parser.combinators import (  # noqa: F401
    bitfield, checksum, choice, delimited, fixed_record, length_prefixed, nested,
    optional, repeat, tlv,
)


def execute(data: bytes, spec: ParserSpec, *, max_input_bytes: int = 16 * 1024 * 1024,
            max_depth: int = 64, max_iterations: int = 100_000,
            require_eof: bool = False) -> dict[str, Any]:
    """Run a specification and return parsed data, byte consumption, and trace."""
    validate_tree(spec)
    if not isinstance(data, bytes):
        raise ParserError("Input must be bytes", code="INVALID_INPUT")
    if len(data) > max_input_bytes:
        raise ParserError("Input exceeds the configured size limit", code="INPUT_TOO_LARGE",
                          context={"length": len(data), "limit": max_input_bytes})
    context = EvalContext(max_input_bytes=max_input_bytes, max_depth=max_depth,
                          max_iterations=max_iterations)
    try:
        parsed = parse_node(spec, data, 0, context)
        consumed = parsed.end
        if require_eof and consumed != len(data):
            raise ParserError("Parser left trailing bytes", code="TRAILING_BYTES",
                              context={"path": "root", "offset": consumed,
                                       "remaining": len(data) - consumed})
        return {
            "ok": True,
            "value": parsed.value,
            "fields": parsed.fields,
            "consumed": consumed,
            "input_length": len(data),
            "remaining": len(data) - consumed,
            "trace": context.trace,
        }
    except ParserError as error:
        return {
            "ok": False,
            "error": error.to_dict(),
            "consumed": context.trace[-1].get("offset", 0) if context.trace else 0,
            "input_length": len(data),
            "trace": context.trace,
        }
