"""Length-prefixed payload parsing."""

from __future__ import annotations

from special_parser.combinators.base import EvalContext, ParseResult, fail, offset_scope, register
from special_parser.spec.parser_spec import ParserSpec


@register("LengthPrefixed")
def parse_length_prefixed(spec: ParserSpec, data: bytes, offset: int,
                          context: EvalContext, path: str, depth: int) -> ParseResult:
    """Read a bounded length field followed by exactly that many payload bytes."""
    from special_parser.combinators.base import require

    width = spec.params["length_width"]
    if not isinstance(width, int) or width < 1 or width > 8:
        raise fail("INVALID_WIDTH", "length_width must be between 1 and 8",
                   path=path, offset=offset, width=width)
    endian = spec.params.get("endian", "le")
    if endian not in ("le", "be"):
        raise fail("INVALID_ENDIAN", "Endian must be le or be", path=path, offset=offset)
    require(data, offset, width, path=path)
    length = int.from_bytes(data[offset:offset + width], "little" if endian == "le" else "big")
    if spec.params.get("includes_prefix", False):
        length -= width
    if length < 0 or length > spec.params.get("max_length", context.max_input_bytes):
        raise fail("INVALID_LENGTH", "Length prefix is outside the configured limit",
                   path=path, offset=offset, length=length)
    payload_start = offset + width
    require(data, payload_start, length, path=path)
    payload_end = payload_start + length
    payload = data[payload_start:payload_end]
    if spec.children:
        if len(spec.children) != 1:
            raise fail("INVALID_CHILD_COUNT", "LengthPrefixed accepts at most one child",
                       path=path, offset=offset, children=len(spec.children))
        from special_parser.combinators.base import parse_node

        with offset_scope(context, payload_start):
            parsed = parse_node(spec.children[0], payload, 0, context, f"{path}/0", depth + 1)
        if parsed.end != length:
            raise fail("PAYLOAD_LENGTH_MISMATCH", "Payload parser did not consume the prefixed length",
                       path=path, offset=payload_start + parsed.end, expected=length, consumed=parsed.end)
        value = parsed.value
        fields = parsed.fields
    else:
        value, fields = payload, {}
    return ParseResult({"length": length, "value": value}, offset, payload_end,
                       {"length": length, "value": value, **fields})
