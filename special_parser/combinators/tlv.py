"""Tag-length-value sequence parsing."""

from __future__ import annotations

from special_parser.combinators.base import EvalContext, ParseResult, fail, offset_scope, register
from special_parser.spec.parser_spec import ParserSpec


@register("TLV")
def parse_tlv(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
              path: str, depth: int) -> ParseResult:
    """Parse TLV entries until the input ends."""
    from special_parser.combinators.base import parse_node, require

    tag_width = spec.params["tag_width"]
    length_width = spec.params["length_width"]
    endian = spec.params.get("endian", "be")
    if not all(isinstance(width, int) and 1 <= width <= 8 for width in (tag_width, length_width)):
        raise fail("INVALID_WIDTH", "TLV tag and length widths must be 1..8",
                   path=path, offset=offset)
    if endian not in ("le", "be"):
        raise fail("INVALID_ENDIAN", "Endian must be le or be", path=path, offset=offset)
    values: list[dict[str, object]] = []
    cursor = offset
    while cursor < len(data):
        context.tick(path=path, offset=cursor)
        require(data, cursor, tag_width + length_width, path=path)
        tag = int.from_bytes(data[cursor:cursor + tag_width], "little" if endian == "le" else "big")
        length_at = cursor + tag_width
        length = int.from_bytes(data[length_at:length_at + length_width],
                                "little" if endian == "le" else "big")
        payload_at = length_at + length_width
        if length > spec.params.get("max_value_length", context.max_input_bytes):
            raise fail("INVALID_LENGTH", "TLV value exceeds the configured limit",
                       path=path, offset=length_at, length=length)
        require(data, payload_at, length, path=path)
        payload = data[payload_at:payload_at + length]
        if spec.children:
            if len(spec.children) != 1:
                raise fail("INVALID_CHILD_COUNT", "TLV accepts at most one value child",
                           path=path, offset=cursor)
            with offset_scope(context, payload_at):
                parsed = parse_node(spec.children[0], payload, 0, context, f"{path}/0", depth + 1)
            if parsed.end != length:
                raise fail("PAYLOAD_LENGTH_MISMATCH", "TLV value parser did not consume the value",
                           path=path, offset=payload_at + parsed.end, expected=length, consumed=parsed.end)
            value = parsed.value
        else:
            value = payload
        values.append({"tag": tag, "length": length, "value": value, "offset": cursor})
        cursor = payload_at + length
    return ParseResult(values, offset, cursor, {"items": values})
