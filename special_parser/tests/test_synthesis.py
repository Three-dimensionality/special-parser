"""End-to-end tests for bounded deterministic parser synthesis."""

from __future__ import annotations

import zlib

from special_parser.app.cli import main
from special_parser.app.gui import _TEXT
from special_parser.spec.contract import parse_contract
from special_parser.synth.cegis import Sample, SynthesisConfig, synthesize


def _fixed_record(timestamp: int, identifier: int, payload: bytes = b"data") -> bytes:
    """Create one u32 timestamp/id record with a CRC32 trailer."""
    body = timestamp.to_bytes(4, "little") + identifier.to_bytes(4, "little") + payload
    return body + zlib.crc32(body).to_bytes(4, "little")


def test_synthesizes_fixed_records_and_checks_crc_contract() -> None:
    """Infer a fixed-record ParserSpec that verifies fields and CRC32."""
    contract = parse_contract(
        "record: fixed(16)\n"
        "field ts: offset=0, type=u32, endian=le, constraint=monotonic\n"
        "field id: offset=4, type=u32, endian=le, constraint=unique\n"
        "field payload: offset=8, length=4\n"
        "field crc: offset=12, type=u32, endian=le, "
        "constraint=checksum(cover=0..12, algo=crc32)\n"
        "assert: consumed_all\n"
    )
    samples = [
        Sample("records-a.bin", _fixed_record(1, 101) + _fixed_record(2, 102)),
        Sample("records-b.bin", _fixed_record(3, 103) + _fixed_record(4, 104)),
    ]

    report = synthesize(samples, contract, config=SynthesisConfig(max_iterations=8))

    assert report["ok"]
    assert report["status"] == "verified"
    assert report["parser_spec"]["kind"] == "FixedRecord"
    assert report["failed_predicates"] == []
    assert all(sample["parsed"]["consumed"] == len(next(
        item.data for item in samples if item.sample_id == sample["sample_id"]))
        for sample in report["sample_results"])


def test_synthesizes_u32_length_prefixed_tlv() -> None:
    """Infer a u32 prefix and repeated one-byte-tag/length TLV payload."""
    def sample(entries: list[tuple[int, bytes]]) -> bytes:
        payload = b"".join(bytes((tag, len(value))) + value for tag, value in entries)
        return len(payload).to_bytes(4, "little") + payload

    samples = [
        Sample("tlv-a.bin", sample([(1, b"abc"), (2, b"x")])),
        Sample("tlv-b.bin", sample([(3, b"de"), (4, b"yz")])),
    ]

    report = synthesize(samples, parse_contract(
        "assert: consumed_all\nassert: length_consistent\n"),
        config=SynthesisConfig(max_iterations=16))

    assert report["ok"]
    assert report["parser_spec"]["kind"] == "LengthPrefixed"
    assert report["parser_spec"]["params"]["length_width"] == 4
    assert report["parser_spec"]["children"][0]["kind"] == "TLV"
    assert report["failed_predicates"] == []


def test_synthesizes_printable_delimited_records() -> None:
    """Infer a UTF-8 semicolon-delimited parser in structure-only mode."""
    samples = [
        Sample("text-a.txt", b"alpha;beta;gamma"),
        Sample("text-b.txt", b"delta;epsilon;zeta"),
    ]

    report = synthesize(samples, config=SynthesisConfig(max_iterations=8))

    assert report["ok"]
    assert report["status"] == "structure_only"
    assert report["parser_spec"]["kind"] == "Delimited"
    assert report["parser_spec"]["params"]["delimiter_hex"] == b";".hex()
    assert all(item["handled"] for item in report["mutation_tests"])


def test_bad_monotonic_sample_fails_with_counterexample_path() -> None:
    """Fail synthesis with a located counterexample when timestamps regress."""
    contract = parse_contract(
        "record: fixed(16)\n"
        "field ts: offset=0, type=u32, endian=le, constraint=monotonic\n"
        "field id: offset=4, type=u32, endian=le, constraint=unique\n"
        "field payload: offset=8, length=4\n"
        "field crc: offset=12, type=u32, endian=le, "
        "constraint=checksum(cover=0..12, algo=crc32)\n"
    )
    samples = [
        Sample("good.bin", _fixed_record(10, 1) + _fixed_record(11, 2)),
        Sample("bad.bin", _fixed_record(12, 3) + _fixed_record(9, 4)),
    ]

    report = synthesize(samples, contract, config=SynthesisConfig(max_iterations=8))

    assert not report["ok"]
    assert report["status"] == "failed"
    assert "bad.bin" in report["failed_samples"]
    counterexample = next(item for item in report["counterexamples"]
                          if item["sample_id"] == "bad.bin")
    assert counterexample["failed_predicate"] == "field_monotonic"
    assert counterexample["suspected_subtree_path"].startswith("root/")
    assert counterexample["trace"]


def test_synth_cli_writes_spec_and_report(tmp_path) -> None:
    """Expose synthesis through the CLI and persist both generated JSON files."""
    sample_dir = tmp_path / "samples"
    sample_dir.mkdir()
    (sample_dir / "a.txt").write_bytes(b"one;two")
    (sample_dir / "b.txt").write_bytes(b"three;four")
    output_dir = tmp_path / "output"

    result = main(["synth", "--samples-dir", str(sample_dir), "--out", str(output_dir), "--json"])

    assert result == 0
    assert (output_dir / "parser_spec.json").is_file()
    assert (output_dir / "synthesis_report.json").is_file()


def test_synth_cli_serializes_binary_field_values(tmp_path) -> None:
    """Write JSON diagnostics even when parsed records include raw byte fields."""
    sample_dir = tmp_path / "binary-samples"
    sample_dir.mkdir()
    (sample_dir / "a.bin").write_bytes(_fixed_record(1, 1) + _fixed_record(2, 2))
    (sample_dir / "b.bin").write_bytes(_fixed_record(3, 3) + _fixed_record(4, 4))
    contract_path = tmp_path / "contract.txt"
    contract_path.write_text(
        "record: fixed(16)\n"
        "field ts: offset=0, type=u32, endian=le, constraint=monotonic\n"
        "field id: offset=4, type=u32, endian=le, constraint=unique\n"
        "field payload: offset=8, length=4\n"
        "field crc: offset=12, type=u32, endian=le, "
        "constraint=checksum(cover=0..12, algo=crc32)\n",
        encoding="utf-8")
    output_dir = tmp_path / "binary-output"

    result = main(["synth", "--samples-dir", str(sample_dir), "--contract", str(contract_path),
                   "--out", str(output_dir), "--json"])

    assert result == 0
    report_text = (output_dir / "synthesis_report.json").read_text(encoding="utf-8")
    assert '"hex"' in report_text


def test_gui_language_catalog_has_chinese_and_english() -> None:
    """Keep the primary desktop controls available in both interface languages."""
    assert {"zh", "en"} == set(_TEXT)
    assert _TEXT["zh"]["analyze"] == "开始解析"
    assert _TEXT["en"]["analyze"] == "Analyze"
    assert _TEXT["zh"]["sample"] != _TEXT["en"]["sample"]


def test_cli_supports_english_human_output(tmp_path, capsys) -> None:
    """Translate the user-facing CLI success summary to English."""
    data_file = tmp_path / "sample.bin"
    spec_file = tmp_path / "spec.json"
    data_file.write_bytes(b"\x01")
    spec_file.write_text(
        '{"kind":"Bytes","params":{"length":1},"children":[]}',
        encoding="utf-8")

    result = main(["analyze", "--file", str(data_file), "--spec", str(spec_file), "--lang", "en"])

    assert result == 0
    assert "Parse succeeded" in capsys.readouterr().out
