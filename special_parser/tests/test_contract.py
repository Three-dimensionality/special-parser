"""Contract DSL parsing and deterministic predicate evaluation tests."""

from __future__ import annotations

import zlib

from special_parser.spec.contract import evaluate_contract, parse_contract
from special_parser.spec.parser_spec import ParserSpec
from special_parser.verify.executor import execute


def _record_spec() -> ParserSpec:
    """Build a two-field fixed-record spec used by contract tests."""
    return ParserSpec("FixedRecord", {"record_size": 12}, [
        ParserSpec("Nested", {}, [
            ParserSpec("Integer", {"name": "ts", "width": 4, "endian": "le"}),
            ParserSpec("Integer", {"name": "id", "width": 4, "endian": "le"}),
            ParserSpec("Checksum", {"name": "crc", "width": 4, "endian": "le",
                                    "algo": "crc32", "cover_start": 0, "cover_end": 8}),
        ]),
    ])


def _make_record(timestamp: int, identifier: int) -> bytes:
    """Create one valid record with a CRC32 over its first eight bytes."""
    body = timestamp.to_bytes(4, "little") + identifier.to_bytes(4, "little")
    return body + zlib.crc32(body).to_bytes(4, "little")


def test_contract_compiles_and_checks_layout_constraints_and_checksum() -> None:
    """Compile the documented DSL form and validate a valid multi-record sample."""
    data = _make_record(10, 1) + _make_record(11, 2)
    spec = _record_spec()
    parsed = execute(data, spec, require_eof=True)
    contract = parse_contract(
        "record: fixed(12)\n"
        "field ts: offset=0, type=u32, endian=le, constraint=monotonic\n"
        "field id: offset=4, type=u32, constraint=unique\n"
        "field crc: offset=8, length=4, constraint=checksum(cover=0..8, algo=crc32)\n"
        "assert: consumed_all\n"
    )

    report = evaluate_contract(contract, parsed, data=data, spec=spec)

    assert report["ok"]
    assert report["failed"] == []
    assert report["total"] == 9


def test_non_monotonic_contract_failure_has_field_detail() -> None:
    """Report a localized predicate failure rather than throwing."""
    data = _make_record(10, 1) + _make_record(9, 2)
    spec = _record_spec()
    parsed = execute(data, spec)
    contract = parse_contract("field ts: offset=0, constraint=monotonic")

    report = evaluate_contract(contract, parsed, data=data, spec=spec)

    assert not report["ok"]
    assert report["failed"][0]["name"] == "field_monotonic"
    assert "值序列" in report["failed"][0]["detail"]


def test_unrecognized_dsl_rows_are_preserved() -> None:
    """Keep unknown DSL lines for manual intervention without raising."""
    contract = parse_contract("field broken: offset=not_a_number\nmeaning: human text")

    assert contract.predicates == []
    assert len(contract.unverifiable) == 2
