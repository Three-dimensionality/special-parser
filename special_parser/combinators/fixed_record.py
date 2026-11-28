"""Fixed-size record parsing."""

from __future__ import annotations

from typing import Any

from special_parser.combinators.base import EvalContext, ParseResult, child, fail, offset_scope, register
from special_parser.spec.parser_spec import ParserSpec


@register("Bytes")
def parse_bytes(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                path: str, depth: int) -> ParseResult:
    """Read an exact number of bytes, optionally decoding them."""
    from special_parser.combinators.base import require

    size = spec.params["length"]
    require(data, offset, size, path=path)
    raw = data[offset:offset + size]
    encoding = spec.params.get("encoding")
    value: Any = raw.decode(encoding) if encoding else raw
    expected = spec.params.get("equals_hex")
    if expected is not None and raw != bytes.fromhex(expected):
        raise fail("LITERAL_MISMATCH", "Bytes did not match the expected literal",
                   path=path, offset=offset, expected_hex=expected)
    return ParseResult(value, offset, offset + size)


@register("Integer")
def parse_integer(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                  path: str, depth: int) -> ParseResult:
    """Read a fixed-width unsigned or signed integer."""
    from special_parser.combinators.base import require

    width = spec.params["width"]
    if not isinstance(width, int) or width < 1 or width > 8:
        raise fail("INVALID_WIDTH", "Integer width must be between 1 and 8 bytes",
                   path=path, offset=offset, width=width)
    require(data, offset, width, path=path)
    endian = spec.params.get("endian", "le")
    if endian not in ("le", "be"):
        raise fail("INVALID_ENDIAN", "Endian must be le or be", path=path, offset=offset)
    value = int.from_bytes(data[offset:offset + width], "little" if endian == "le" else "big",
                           signed=bool(spec.params.get("signed", False)))
    return ParseResult(value, offset, offset + width)


@register("FixedRecord")
def parse_fixed_record(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                       path: str, depth: int) -> ParseResult:
    """Parse repeated fixed-size records and enforce complete record boundaries."""
    record_size = spec.params["record_size"]
    if not isinstance(record_size, int) or record_size < 1:
        raise fail("INVALID_RECORD_SIZE", "record_size must be a positive integer",
                   path=path, offset=offset, record_size=record_size)
    records: list[Any] = []
    field_rows: list[dict[str, Any]] = []
    cursor = offset
    while cursor < len(data):
        context.tick(path=path, offset=cursor)
        end = cursor + record_size
        if end > len(data):
            raise fail("INCOMPLETE_RECORD", "Input has a partial fixed-size record",
                       path=path, offset=cursor, record_size=record_size,
                       available=len(data) - cursor)
        if not spec.children:
            records.append(data[cursor:end])
            field_rows.append({})
        else:
            local = data[cursor:end]
            local_cursor = 0
            values: list[Any] = []
            fields: dict[str, Any] = {}
            with offset_scope(context, cursor):
                for index in range(len(spec.children)):
                    parsed = child(spec, index, local, local_cursor, context, path, depth)
                    if parsed.end <= local_cursor and parsed.end != 0:
                        raise fail("NO_PROGRESS", "Record child did not advance", path=path,
                                   offset=cursor + local_cursor)
                    local_cursor = parsed.end
                    values.append(parsed.value)
                    fields.update(parsed.fields)
            if local_cursor != record_size:
                raise fail("RECORD_SIZE_MISMATCH", "Record children did not consume record_size",
                           path=path, offset=cursor + local_cursor, expected=record_size,
                           consumed=local_cursor)
            records.append(values[0] if len(values) == 1 else values)
            field_rows.append(fields)
        cursor = end
    return ParseResult(records, offset, cursor, {"records": records, "record_fields": field_rows})
