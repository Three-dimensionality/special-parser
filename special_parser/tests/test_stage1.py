"""Stage-one ParserSpec interpreter and CLI tests."""

from __future__ import annotations

import json
import zlib

from special_parser.app.cli import main
from special_parser.spec.parser_spec import ParserSpec
from special_parser.verify.executor import execute


def test_fixed_records_with_crc32() -> None:
    """Parse repeated fixed records and verify embedded CRC32 values."""
    chunks = []
    for timestamp, identifier in ((10, 4), (11, 5)):
        body = timestamp.to_bytes(4, "little") + identifier.to_bytes(2, "little") + b"xy"
        chunks.append(body + zlib.crc32(body).to_bytes(4, "little"))
    spec = ParserSpec(
        "FixedRecord",
        {"record_size": 12},
        [ParserSpec("Nested", {}, [
            ParserSpec("Integer", {"name": "timestamp", "width": 4, "endian": "le"}),
            ParserSpec("Integer", {"name": "id", "width": 2, "endian": "le"}),
            ParserSpec("Bytes", {"name": "payload", "length": 2}),
            ParserSpec("Checksum", {"name": "crc", "width": 4, "endian": "le",
                                    "algo": "crc32", "cover_start": 0, "cover_end": 8}),
        ])],
    )

    result = execute(b"".join(chunks), spec, require_eof=True)

    assert result["ok"]
    assert result["consumed"] == 24
    assert len(result["value"]) == 2
    assert result["value"][0][-1] == zlib.crc32(chunks[0][:8])
    integer_entries = [event["offset"] for event in result["trace"]
                       if event["event"] == "enter" and event["kind"] == "Integer"]
    assert integer_entries == [0, 4, 12, 16]


def test_length_prefixed_tlv() -> None:
    """Parse a little-endian length block containing TLV entries."""
    payload = b"\x01\x03abc\x02\x01z"
    data = len(payload).to_bytes(4, "little") + payload
    spec = ParserSpec("LengthPrefixed", {"length_width": 4, "endian": "le"}, [
        ParserSpec("TLV", {"tag_width": 1, "length_width": 1, "endian": "be"}),
    ])

    result = execute(data, spec, require_eof=True)

    assert result["ok"]
    assert [entry["tag"] for entry in result["value"]["value"]] == [1, 2]


def test_delimited_records_and_bitfield() -> None:
    """Parse delimited text and extract named bit ranges."""
    parsed = execute(b"alpha;beta;gamma", ParserSpec(
        "Delimited", {"delimiter": ";", "encoding": "utf-8"}))
    bits = execute(b"\xB1", ParserSpec("BitField", {
        "width": 1, "endian": "be",
        "fields": [{"name": "low", "lsb": 0, "width": 4},
                   {"name": "high", "lsb": 4, "width": 4}],
    }))

    assert parsed["ok"] and parsed["value"] == ["alpha", "beta", "gamma"]
    assert bits["ok"] and bits["value"] == {"low": 1, "high": 11}


def test_truncated_input_returns_structured_error() -> None:
    """Return a structured failure instead of raising on truncated data."""
    result = execute(b"\x01", ParserSpec("Integer", {"width": 4, "endian": "be"}))

    assert not result["ok"]
    assert result["error"]["code"] == "TRUNCATED_INPUT"
    assert result["trace"][-1]["event"] == "error"


def test_repeat_optional_and_choice() -> None:
    """Run bounded repeat and ordered choice with an end-of-input optional."""
    spec = ParserSpec("Nested", {}, [
        ParserSpec("Repeat", {"count": 2}, [
            ParserSpec("Choice", {}, [
                ParserSpec("Integer", {"width": 1}),
                ParserSpec("Bytes", {"length": 1}),
            ]),
        ]),
        ParserSpec("Optional", {}, [ParserSpec("Integer", {"width": 2})]),
    ])

    result = execute(b"\x03\x09", spec, require_eof=True)

    assert result["ok"]
    assert result["value"] == [[3, 9], None]
    assert result["consumed"] == 2


def test_cli_analyze_json(tmp_path) -> None:
    """Expose the hand-authored parser through the stage-one CLI."""
    data_file = tmp_path / "sample.bin"
    spec_file = tmp_path / "spec.json"
    data_file.write_bytes(b"\x07\x08")
    spec_file.write_text(json.dumps(ParserSpec("Bytes", {"length": 2}).to_dict()),
                         encoding="utf-8")

    # CLI output is deliberately tested through its public entry point.
    assert main(["analyze", "--file", str(data_file), "--spec", str(spec_file), "--json"]) == 0


def test_cli_contract_exit_code_for_failure(tmp_path) -> None:
    """Return a failing CLI status when a compiled contract predicate fails."""
    data_file = tmp_path / "sample.bin"
    spec_file = tmp_path / "spec.json"
    contract_file = tmp_path / "contract.txt"
    data_file.write_bytes(b"\x07\x08")
    spec_file.write_text(json.dumps(ParserSpec("Bytes", {"name": "payload", "length": 2}).to_dict()),
                         encoding="utf-8")
    contract_file.write_text("field payload: offset=1, length=2\n", encoding="utf-8")

    assert main(["analyze", "--file", str(data_file), "--spec", str(spec_file),
                 "--contract", str(contract_file), "--json"]) == 2
