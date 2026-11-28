"""Infer bounded structural atoms from sample bytes and an optional contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import gcd
from typing import Iterable

from special_parser.spec.contract import FunctionContract

MAX_SAMPLE_BYTES = 16 * 1024 * 1024
DELIMITERS = (b";", b",", b"\t", b"|", b"\n", b"\r\n")
PREFIX_WIDTHS = (1, 2, 4)
ENDIANS = ("le", "be")
TLV_WIDTHS = (1, 2, 4)


@dataclass(slots=True)
class PrefixCandidate:
    """A fixed-width length prefix that matches every supplied sample."""

    width: int
    endian: str


@dataclass(slots=True)
class TLVCandidate:
    """Tag/length widths and byte order that parse every prefixed payload."""

    tag_width: int
    length_width: int
    endian: str


@dataclass(slots=True)
class AtomInference:
    """Finite set of structure hints used to construct initial ParserSpecs."""

    sample_count: int
    sample_lengths: list[int]
    record_sizes: list[int] = field(default_factory=list)
    delimiters: list[bytes] = field(default_factory=list)
    length_prefixes: list[PrefixCandidate] = field(default_factory=list)
    tlv_shapes: list[TLVCandidate] = field(default_factory=list)
    checksum_offsets: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _gcd_lengths(lengths: list[int]) -> int:
    """Return a positive common divisor for the observed sample lengths."""
    common = 0
    for length in lengths:
        common = gcd(common, length)
    return common


def _contract_record_sizes(contract: FunctionContract | None) -> list[int]:
    """Get declared fixed-record sizes from known contract predicates."""
    if contract is None:
        return []
    return sorted({
        int(predicate.params["record_size"])
        for predicate in contract.predicates
        if predicate.name == "record_layout" and isinstance(predicate.params.get("record_size"), int)
        and predicate.params["record_size"] > 0
    })


def _contract_checksum_offsets(contract: FunctionContract | None) -> list[int]:
    """Get checksum field offsets from contract layout declarations."""
    if contract is None:
        return []
    checksum_fields: set[str] = set()
    for predicate in contract.predicates:
        name = predicate.params.get("field")
        if isinstance(name, str) and predicate.name == "field_checksum":
            checksum_fields.add(name)
    fields: dict[str, dict[str, object]] = {}
    for predicate in contract.predicates:
        name = predicate.params.get("field")
        if isinstance(name, str) and name in checksum_fields:
            fields.setdefault(name, {}).update(predicate.params)
    return sorted({
        int(values["offset"])
        for values in fields.values()
        if "offset" in values
    })


def _has_tlv_layout(data: bytes, shape: TLVCandidate) -> bool:
    """Check that bytes contain at least one complete TLV and no partial entry."""
    cursor = 0
    count = 0
    while cursor < len(data):
        prefix = shape.tag_width + shape.length_width
        if len(data) - cursor < prefix:
            return False
        length_at = cursor + shape.tag_width
        length = int.from_bytes(data[length_at:length_at + shape.length_width],
                                "little" if shape.endian == "le" else "big")
        cursor = length_at + shape.length_width + length
        if cursor > len(data):
            return False
        count += 1
        if count > 100_000:
            return False
    return cursor == len(data) and count > 0


def infer_atoms(samples: Iterable[bytes], contract: FunctionContract | None = None) -> AtomInference:
    """Infer finite, deterministic structural hints from bounded samples."""
    sample_list = list(samples)
    if not sample_list:
        return AtomInference(sample_count=0, sample_lengths=[], notes=["no samples supplied"])
    if any(not isinstance(sample, bytes) for sample in sample_list):
        raise ValueError("all samples must be bytes")
    if any(len(sample) > MAX_SAMPLE_BYTES for sample in sample_list):
        raise ValueError("sample exceeds the 16 MiB inference limit")

    lengths = [len(sample) for sample in sample_list]
    inference = AtomInference(sample_count=len(sample_list), sample_lengths=lengths)
    declared_sizes = _contract_record_sizes(contract)
    if declared_sizes:
        inference.record_sizes.extend(
            size for size in declared_sizes if all(length > 0 and length % size == 0 for length in lengths)
        )
    if not inference.record_sizes:
        common = _gcd_lengths(lengths)
        if common > 0:
            inference.record_sizes.append(common)
    if len(set(lengths)) == 1 and lengths[0] > 0 and lengths[0] not in inference.record_sizes:
        inference.record_sizes.append(lengths[0])

    for delimiter in DELIMITERS:
        if all(delimiter in sample for sample in sample_list):
            inference.delimiters.append(delimiter)

    for width in PREFIX_WIDTHS:
        for endian in ENDIANS:
            if all(len(sample) >= width and
                   int.from_bytes(sample[:width], "little" if endian == "le" else "big") == len(sample) - width
                   for sample in sample_list):
                inference.length_prefixes.append(PrefixCandidate(width=width, endian=endian))

    for prefix in inference.length_prefixes:
        for tag_width in TLV_WIDTHS:
            for length_width in TLV_WIDTHS:
                for endian in ENDIANS:
                    shape = TLVCandidate(tag_width, length_width, endian)
                    if all(_has_tlv_layout(sample[prefix.width:], shape) for sample in sample_list):
                        inference.tlv_shapes.append(shape)

    inference.checksum_offsets = _contract_checksum_offsets(contract)
    if not inference.delimiters and not inference.record_sizes and not inference.length_prefixes:
        inference.notes.append("no common delimiter, fixed boundary, or length prefix was identified")
    if inference.record_sizes:
        inference.notes.append(f"record-size candidates: {inference.record_sizes}")
    if inference.length_prefixes:
        inference.notes.append(f"length-prefix candidates: {len(inference.length_prefixes)}")
    if inference.tlv_shapes:
        inference.notes.append(f"TLV shape candidates: {len(inference.tlv_shapes)}")
    return inference
