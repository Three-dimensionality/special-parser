"""Delimited byte or text record parsing."""

from __future__ import annotations

from typing import Any

from special_parser.combinators.base import EvalContext, ParseResult, fail, register
from special_parser.spec.parser_spec import ParserSpec


@register("Delimited")
def parse_delimited(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
                    path: str, depth: int) -> ParseResult:
    """Split the remaining input into bounded delimiter-separated records."""
    delimiter = bytes.fromhex(spec.params["delimiter_hex"]) if "delimiter_hex" in spec.params else \
        str(spec.params["delimiter"]).encode(spec.params.get("encoding", "utf-8"))
    if not delimiter:
        raise fail("INVALID_DELIMITER", "Delimiter must not be empty", path=path, offset=offset)
    raw = data[offset:]
    chunks = raw.split(delimiter)
    if spec.params.get("drop_trailing_empty", True) and chunks and chunks[-1] == b"":
        chunks.pop()
    limit = spec.params.get("max_records", context.max_iterations)
    if len(chunks) > limit:
        raise fail("ITERATION_LIMIT", "Delimited record limit exceeded", path=path,
                   offset=offset, limit=limit)
    encoding = spec.params.get("encoding", "utf-8")
    records: list[Any] = []
    fields: list[dict[str, Any]] = []
    cursor = offset
    for index, chunk in enumerate(chunks):
        context.tick(path=f"{path}/{index}", offset=cursor)
        value: Any = chunk.decode(encoding) if encoding else chunk
        records.append(value)
        fields.append({"record": value, "offset": cursor, "length": len(chunk)})
        cursor += len(chunk)
        if index < len(chunks) - 1 or raw.endswith(delimiter):
            cursor += len(delimiter)
    return ParseResult(records, offset, len(data), {"records": records, "record_fields": fields})
