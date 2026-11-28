"""Bit-field extraction from a fixed-width integer."""

from __future__ import annotations

from typing import Any

from special_parser.combinators.base import EvalContext, ParseResult, fail, register
from special_parser.spec.parser_spec import ParserSpec


@register("BitField")
def parse_bitfield(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                   path: str, depth: int) -> ParseResult:
    """Extract named bit ranges, where bit zero is the least-significant bit."""
    from special_parser.combinators.base import require

    width = spec.params["width"]
    endian = spec.params.get("endian", "be")
    if not isinstance(width, int) or width < 1 or width > 8:
        raise fail("INVALID_WIDTH", "BitField width must be between 1 and 8 bytes",
                   path=path, offset=offset)
    if endian not in ("le", "be"):
        raise fail("INVALID_ENDIAN", "Endian must be le or be", path=path, offset=offset)
    require(data, offset, width, path=path)
    raw_value = int.from_bytes(data[offset:offset + width], "little" if endian == "le" else "big")
    total_bits = width * 8
    result: dict[str, Any] = {}
    for item in spec.params["fields"]:
        if not isinstance(item, dict):
            raise fail("INVALID_BIT_FIELD", "Each bit field must be an object", path=path, offset=offset)
        name, start, bits = item["name"], item["lsb"], item["width"]
        if not isinstance(name, str) or not isinstance(start, int) or not isinstance(bits, int) or \
                start < 0 or bits < 1 or start + bits > total_bits:
            raise fail("INVALID_BIT_FIELD", "Bit range is outside the source value",
                       path=path, offset=offset, field=item)
        value = (raw_value >> start) & ((1 << bits) - 1)
        if item.get("signed", False) and value & (1 << (bits - 1)):
            value -= 1 << bits
        result[name] = value
    return ParseResult(result, offset, offset + width, result)
