"""Embedded checksum parsing and verification."""

from __future__ import annotations

import binascii
import zlib

from special_parser.combinators.base import EvalContext, ParseResult, fail, register
from special_parser.spec.parser_spec import ParserSpec


@register("Checksum")
def parse_checksum(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                   path: str, depth: int) -> ParseResult:
    """Read and verify a checksum stored at the current offset."""
    from special_parser.combinators.base import require

    width = spec.params["width"]
    algo_value = spec.params["algo"]
    if not isinstance(algo_value, str):
        raise fail("INVALID_CHECKSUM_ALGORITHM", "Checksum algo must be a string",
                   path=path, offset=offset)
    algo = algo_value.lower()
    endian = spec.params.get("endian", "be")
    if not isinstance(width, int) or width < 1 or width > 4:
        raise fail("INVALID_WIDTH", "Checksum width must be between 1 and 4 bytes",
                   path=path, offset=offset)
    if endian not in ("le", "be"):
        raise fail("INVALID_ENDIAN", "Endian must be le or be", path=path, offset=offset)
    start = spec.params.get("cover_start", 0)
    end = spec.params.get("cover_end", offset)
    if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start or end > len(data):
        raise fail("INVALID_CHECKSUM_RANGE", "Checksum coverage range is invalid",
                   path=path, offset=offset, cover_start=start, cover_end=end)
    payload = data[start:end]
    if algo == "crc32":
        calculated = zlib.crc32(payload) & 0xFFFFFFFF
    elif algo == "crc16":
        calculated = binascii.crc_hqx(payload, 0xFFFF)
    elif algo == "adler32":
        calculated = zlib.adler32(payload) & 0xFFFFFFFF
    elif algo == "sum":
        calculated = sum(payload) & ((1 << (8 * width)) - 1)
    else:
        raise fail("UNKNOWN_CHECKSUM", "Unsupported checksum algorithm",
                   path=path, offset=offset, algo=algo)
    require(data, offset, width, path=path)
    stored = int.from_bytes(data[offset:offset + width], "little" if endian == "le" else "big")
    if stored != calculated:
        raise fail("CHECKSUM_MISMATCH", "Stored checksum does not match calculated value",
                   path=path, offset=offset, expected=calculated, actual=stored, algo=algo)
    return ParseResult(stored, offset, offset + width,
                       {"checksum": stored, "checksum_algorithm": algo,
                        "checksum_coverage": [start, end]})
