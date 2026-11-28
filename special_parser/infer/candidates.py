"""Build a finite initial ParserSpec candidate set from inferred atoms."""

from __future__ import annotations

from typing import Any

from special_parser.infer.atoms import AtomInference
from special_parser.spec.contract import FunctionContract
from special_parser.spec.parser_spec import ParserSpec


def _contract_fields(contract: FunctionContract | None) -> dict[str, dict[str, Any]]:
    """Combine declared layout and constraint parameters by field name."""
    fields: dict[str, dict[str, Any]] = {}
    if contract is None:
        return fields
    for predicate in contract.predicates:
        field_name = predicate.params.get("field")
        if isinstance(field_name, str):
            fields.setdefault(field_name, {}).update(predicate.params)
    return fields


def _field_width(field: dict[str, Any], next_offset: int | None, record_size: int) -> int | None:
    """Derive a field width from DSL properties or the next field boundary."""
    if isinstance(field.get("length"), int) and field["length"] > 0:
        return field["length"]
    field_type = field.get("type")
    if isinstance(field_type, str) and field_type[:1] in ("u", "i") and field_type[1:].isdigit():
        bits = int(field_type[1:])
        if bits > 0 and bits % 8 == 0:
            return bits // 8
    if next_offset is not None:
        return next_offset - int(field["offset"])
    return record_size - int(field["offset"])


def _field_node(name: str, field: dict[str, Any], width: int) -> ParserSpec:
    """Create one primitive parser node from a contract field declaration."""
    params: dict[str, Any] = {"name": name}
    field_type = str(field.get("type", "bytes")).lower()
    endian = str(field.get("endian", "le"))
    if field.get("kind") == "checksum":
        return ParserSpec("Checksum", {
            **params,
            "width": width,
            "endian": endian,
            "algo": field["algo"],
            "cover_start": field["cover_start"],
            "cover_end": field["cover_end"],
        })
    if field_type == "checksum":
        return ParserSpec("Checksum", {
            **params, "width": width, "endian": endian,
            "algo": str(field.get("algo", "crc32")),
            "cover_start": int(field.get("cover_start", 0)),
            "cover_end": int(field.get("cover_end", int(field["offset"]))),
        })
    if field_type.startswith(("u", "i")) and field_type[1:].isdigit():
        return ParserSpec("Integer", {
            **params, "width": width, "endian": endian, "signed": field_type.startswith("i"),
        })
    if field_type == "text":
        return ParserSpec("Bytes", {**params, "length": width, "encoding": "utf-8"})
    return ParserSpec("Bytes", {**params, "length": width})


def _fixed_record_spec(record_size: int, contract: FunctionContract | None) -> ParserSpec:
    """Create a fixed-record spec, using contract offsets when available."""
    fields = _contract_fields(contract)
    positioned = sorted(
        ((int(value["offset"]), name, value) for name, value in fields.items()
         if isinstance(value.get("offset"), int)),
        key=lambda item: (item[0], item[1]),
    )
    if not positioned:
        return ParserSpec("FixedRecord", {"record_size": record_size})
    children: list[ParserSpec] = []
    cursor = 0
    for index, (offset, name, field) in enumerate(positioned):
        if offset < cursor or offset >= record_size:
            continue
        if offset > cursor:
            children.append(ParserSpec("Bytes", {"name": f"_padding_{cursor}", "length": offset - cursor}))
            cursor = offset
        next_offset = positioned[index + 1][0] if index + 1 < len(positioned) else None
        width = _field_width(field, next_offset, record_size)
        if width is None or width < 1 or offset + width > record_size:
            continue
        children.append(_field_node(name, field, width))
        cursor += width
    if cursor < record_size:
        children.append(ParserSpec("Bytes", {"name": f"_padding_{cursor}", "length": record_size - cursor}))
    if not children:
        return ParserSpec("FixedRecord", {"record_size": record_size})
    return ParserSpec("FixedRecord", {"record_size": record_size}, [
        ParserSpec("Nested", {}, children),
    ])


def _looks_like_delimited_text(samples: list[bytes], delimiter: bytes) -> bool:
    """Require printable UTF-8 content before preferring a text delimiter."""
    for sample in samples:
        try:
            text = sample.decode("utf-8")
        except UnicodeDecodeError:
            return False
        printable = sum(character.isprintable() or character in "\r\n\t" for character in text)
        if not text or printable / len(text) < 0.9 or delimiter.decode("ascii") not in text:
            return False
    return True


def generate_candidates(atoms: AtomInference,
                        contract: FunctionContract | None = None,
                        samples: list[bytes] | None = None) -> list[ParserSpec]:
    """Generate bounded candidates in deterministic priority order."""
    candidates: list[ParserSpec] = []
    seen: set[str] = set()

    def add(spec: ParserSpec) -> None:
        """Append a unique tree by its canonical JSON-compatible representation."""
        key = repr(spec.to_dict())
        if key not in seen:
            candidates.append(spec)
            seen.add(key)

    source_samples = samples or []
    textual_delimiters = [
        delimiter for delimiter in atoms.delimiters
        if source_samples and _looks_like_delimited_text(source_samples, delimiter)
    ]
    for delimiter in textual_delimiters:
        try:
            add(ParserSpec("Delimited", {"delimiter_hex": delimiter.hex(), "encoding": "utf-8"}))
        except ValueError:
            continue

    for prefix in atoms.length_prefixes:
        shapes = [shape for shape in atoms.tlv_shapes]
        if shapes:
            for shape in shapes:
                add(ParserSpec("LengthPrefixed", {
                    "length_width": prefix.width, "endian": prefix.endian,
                    "max_length": 16 * 1024 * 1024,
                }, [ParserSpec("TLV", {
                    "tag_width": shape.tag_width, "length_width": shape.length_width,
                    "endian": shape.endian, "max_value_length": 16 * 1024 * 1024,
                })]))
        else:
            add(ParserSpec("LengthPrefixed", {
                "length_width": prefix.width, "endian": prefix.endian,
                "max_length": 16 * 1024 * 1024,
            }))

    declared_fixed_record = bool(contract and any(
        predicate.name == "record_layout" for predicate in contract.predicates))
    if declared_fixed_record or (not textual_delimiters and not atoms.length_prefixes):
        for record_size in atoms.record_sizes:
            add(_fixed_record_spec(record_size, contract))

    if not candidates and atoms.sample_lengths:
        largest = max(atoms.sample_lengths)
        if largest > 0:
            add(ParserSpec("Bytes", {"length": largest}))
    return candidates
