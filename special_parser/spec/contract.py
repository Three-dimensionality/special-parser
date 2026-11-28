"""Parser and compiler for the small declarative function-contract DSL."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable


class ContractError(Exception):
    """Structured contract parsing or evaluation error."""

    def __init__(self, message: str, *, code: str = "INVALID_CONTRACT",
                 context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.context = context or {}

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible error object."""
        return {"code": self.code, "message": str(self), "context": self.context}


Checker = Callable[[dict[str, Any], dict[str, Any]], tuple[bool, str]]


@dataclass(slots=True)
class Predicate:
    """One compiled deterministic contract condition."""

    name: str
    params: dict[str, Any]
    check: Checker

    def evaluate(self, parsed: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
        """Evaluate this predicate and convert expected data errors to diagnostics."""
        try:
            return self.check(parsed, ctx)
        except (KeyError, TypeError, ValueError, IndexError, OverflowError) as error:
            return False, f"无法定位或检查契约数据：{error}"


@dataclass(slots=True)
class FunctionContract:
    """Raw contract text, compiled predicates, and unsupported source lines."""

    raw_text: str
    predicates: list[Predicate] = field(default_factory=list)
    unverifiable: list[str] = field(default_factory=list)
    status: str = "parsed"


_FIELD_LINE = re.compile(r"^field\s+([A-Za-z_][A-Za-z0-9_.-]*)\s*:\s*(.*)$")
_RECORD_LINE = re.compile(r"^record\s*:\s*fixed\(\s*(\d+)\s*\)\s*$", re.IGNORECASE)
_RANGE = re.compile(r"^(-?\d+)\s*\.\.\s*(-?\d+)$")
_CONSTRAINT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*)\))?$")
_KNOWN_PROPERTIES = frozenset({"offset", "type", "endian", "length", "constraint"})


def _split_properties(text: str) -> list[str]:
    """Split comma-separated properties while preserving commas in parentheses."""
    parts: list[str] = []
    start = depth = 0
    for index, character in enumerate(text):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def _parse_assignment(part: str) -> tuple[str, str] | None:
    """Parse a single `key=value` property."""
    if "=" not in part:
        return None
    key, value = part.split("=", 1)
    key = key.strip()
    value = value.strip()
    if not key or not value:
        return None
    return key, value


def parse_contract(raw_text: str) -> FunctionContract:
    """Parse known DSL rows; retain unsupported rows as unverifiable text."""
    if not isinstance(raw_text, str):
        raise ContractError("Contract input must be text", context={"type": type(raw_text).__name__})
    contract = FunctionContract(raw_text=raw_text)
    fields_in_order: list[str] = []

    for line_number, raw_line in enumerate(raw_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        record_match = _RECORD_LINE.fullmatch(line)
        if record_match:
            contract.predicates.append(Predicate(
                "record_layout", {"record_size": int(record_match.group(1)), "line": line_number},
                _check_record_layout))
            continue
        assertion = re.fullmatch(r"assert\s*:\s*([A-Za-z_][A-Za-z0-9_]*)", line, re.IGNORECASE)
        if assertion:
            assertion_name = assertion.group(1).lower()
            if assertion_name == "consumed_all":
                contract.predicates.append(Predicate(
                    "consumed_all", {"line": line_number},
                    lambda parsed, ctx: (parsed.get("consumed") == len(ctx.get("data", b"")),
                                         f"consumed={parsed.get('consumed')}，input_length={len(ctx.get('data', b''))}")))
                continue
            if assertion_name == "length_consistent":
                contract.predicates.append(Predicate(
                    "length_consistency", {"line": line_number}, _check_length_consistency))
                continue
            contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
            continue
        field_match = _FIELD_LINE.fullmatch(line)
        if field_match:
            field_name, rest = field_match.groups()
            properties: dict[str, str] = {}
            invalid = False
            for part in _split_properties(rest):
                assignment = _parse_assignment(part)
                if assignment is None:
                    invalid = True
                    break
                key, value = assignment
                if key not in _KNOWN_PROPERTIES or key in properties:
                    contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                    invalid = True
                    break
                properties[key] = value
            if invalid:
                if not any(item.endswith(raw_line) for item in contract.unverifiable):
                    contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                continue
            params: dict[str, Any] = {"field": field_name, "line": line_number}
            try:
                if "offset" in properties:
                    params["offset"] = int(properties["offset"], 0)
                if "length" in properties:
                    params["length"] = int(properties["length"], 0)
                if "type" in properties:
                    params["type"] = properties["type"].lower()
                if "endian" in properties:
                    params["endian"] = properties["endian"].lower()
            except ValueError:
                contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                continue
            if any(key in params and params[key] < 0 for key in ("offset", "length")):
                contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                continue
            if "endian" in params and params["endian"] not in ("le", "be"):
                contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                continue
            if "type" in params and not re.fullmatch(r"(?:[ui]\d+|bytes|text|checksum)", params["type"]):
                contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                continue
            if any(key in params for key in ("offset", "length", "type", "endian")):
                contract.predicates.append(Predicate("field_layout", params, _check_field_layout))
            if "constraint" in properties:
                constraint = _parse_constraint(properties["constraint"])
                if constraint is None:
                    contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")
                    continue
                contract.predicates.append(Predicate(
                    f"field_{constraint['kind']}",
                    {**params, **constraint},
                    _constraint_checker(constraint["kind"])))
            fields_in_order.append(field_name)
            continue
        contract.unverifiable.append(f"第 {line_number} 行：{raw_line}")

    if len(fields_in_order) > 1:
        contract.predicates.append(Predicate(
            "field_order", {"fields": fields_in_order}, _check_field_order))
    contract.status = "compiled" if contract.predicates else "no_verifiable_predicates"
    return contract


def _parse_constraint(value: str) -> dict[str, Any] | None:
    """Parse a supported field constraint expression."""
    match = _CONSTRAINT.fullmatch(value.strip())
    if not match:
        return None
    kind, arguments = match.groups()
    kind = kind.lower()
    if kind in {"monotonic", "unique"} and arguments is None:
        return {"kind": kind}
    if kind == "range" and arguments is not None:
        range_match = _RANGE.fullmatch(arguments.strip())
        if range_match:
            low, high = map(int, range_match.groups())
            return {"kind": kind, "minimum": low, "maximum": high} if low <= high else None
    if kind == "checksum" and arguments is not None:
        values: dict[str, str] = {}
        for item in _split_properties(arguments):
            assignment = _parse_assignment(item)
            if assignment is None:
                return None
            key, raw_value = assignment
            if key not in {"cover", "algo"} or key in values:
                return None
            values[key] = raw_value
        coverage = _RANGE.fullmatch(values.get("cover", ""))
        algorithm = values.get("algo", "").lower()
        if coverage and algorithm in {"crc32", "crc16", "adler32", "sum"}:
            start, end = map(int, coverage.groups())
            if start <= end:
                return {"kind": kind, "cover_start": start, "cover_end": end,
                        "algo": algorithm}
    return None


def _field_nodes(parsed: dict[str, Any], field_name: str) -> list[dict[str, Any]]:
    """Find trace entries for the named field."""
    return [item for item in parsed.get("trace", [])
            if item.get("event") == "enter" and item.get("name") == field_name]


def _field_values(parsed: dict[str, Any], field_name: str) -> list[Any]:
    """Collect a named field's values across records or a single parse."""
    fields = parsed.get("fields", {})
    record_fields = fields.get("record_fields")
    if isinstance(record_fields, list):
        return [row[field_name] for row in record_fields if isinstance(row, dict) and field_name in row]
    if field_name in fields:
        value = fields[field_name]
        return value if isinstance(value, list) else [value]
    for event in parsed.get("trace", []):
        if event.get("event") == "exit" and event.get("name") == field_name and "value" in event:
            return [event["value"]]
    return []


def _record_size(spec: Any) -> int | None:
    """Return a fixed-record size when present at the root."""
    return spec.params.get("record_size") if getattr(spec, "kind", None) == "FixedRecord" else None


def _check_record_layout(parsed: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
    """Check record size and sample divisibility."""
    size = ctx["predicate"].params["record_size"]
    spec_size = _record_size(ctx.get("spec"))
    data = ctx.get("data", b"")
    records = parsed.get("value")
    record_count = len(records) if isinstance(records, list) else None
    expected_count = len(data) // size if size else None
    valid = (spec_size == size and size > 0 and len(data) % size == 0 and
             record_count == expected_count and parsed.get("ok", False))
    return valid, (f"契约记录大小={size}，规格记录大小={spec_size}，样本长度={len(data)}，"
                   f"解析记录数={record_count}，预期记录数={expected_count}")


def _check_field_layout(parsed: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
    """Check named field presence, offset, declared type, endian, and width."""
    params = ctx["predicate"].params
    name = params["field"]
    nodes = _field_nodes(parsed, name)
    if not nodes:
        return False, f"未找到字段 {name} 的解析轨迹"
    spec = ctx.get("spec")
    size = _record_size(spec)
    details: list[str] = []
    valid = True
    for node in nodes:
        node_params = node.get("params", {})
        offset = node["offset"] % size if size else node["offset"]
        if "offset" in params and offset != params["offset"]:
            valid = False
            details.append(f"offset={offset}，期望 {params['offset']}")
        if "endian" in params and node_params.get("endian", "be") != params["endian"]:
            valid = False
            details.append(f"endian={node_params.get('endian', 'be')}，期望 {params['endian']}")
        if "length" in params:
            actual_length = _node_width(node, node_params)
            if actual_length != params["length"]:
                valid = False
                details.append(f"length={actual_length}，期望 {params['length']}")
        if "type" in params:
            expected_type = params["type"]
            actual_type = _node_type(node, node_params)
            checksum_width_matches = (
                node.get("kind") == "Checksum"
                and expected_type[:1] in ("u", "i")
                and expected_type[1:].isdigit()
                and int(expected_type[1:]) == node_params.get("width", 0) * 8
            )
            if expected_type != actual_type and not checksum_width_matches:
                valid = False
                details.append(f"type={actual_type}，期望 {expected_type}")
    return valid, "; ".join(details) if details else f"字段 {name} 布局匹配"


def _node_width(node: dict[str, Any], params: dict[str, Any]) -> int | None:
    """Derive the consumed fixed width represented by one trace node."""
    if node.get("kind") == "Bytes":
        return params.get("length")
    return params.get("width", params.get("length_width") if node.get("kind") == "LengthPrefixed" else None)


def _node_type(node: dict[str, Any], params: dict[str, Any]) -> str:
    """Map a trace node to the DSL's primitive type notation."""
    kind = node.get("kind")
    if kind == "Integer":
        return ("i" if params.get("signed", False) else "u") + str(params.get("width", 0) * 8)
    if kind == "Bytes":
        return "text" if params.get("encoding") else "bytes"
    if kind == "Checksum":
        return "checksum"
    return str(kind).lower()


def _check_field_order(parsed: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
    """Verify declared DSL field order against parser trace order."""
    expected = ctx["predicate"].params["fields"]
    first_offsets = {}
    for name in expected:
        nodes = _field_nodes(parsed, name)
        if not nodes:
            return False, f"未找到字段 {name}"
        first_offsets[name] = nodes[0]["offset"]
    ordered = sorted(expected, key=lambda name: first_offsets[name])
    return ordered == expected, f"解析顺序={ordered}，契约顺序={expected}"


def _constraint_checker(kind: str) -> Checker:
    """Create the deterministic checker corresponding to a supported constraint."""
    def check(parsed: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
        params = ctx["predicate"].params
        name = params["field"]
        values = _field_values(parsed, name)
        if not values:
            return False, f"没有可检查的字段值：{name}"
        if kind == "monotonic":
            valid = all(isinstance(a, (int, float)) and isinstance(b, (int, float)) and a <= b
                        for a, b in zip(values, values[1:]))
            return valid, f"{name} 值序列={values}"
        if kind == "unique":
            try:
                valid = len(values) == len(set(values))
            except TypeError:
                valid = False
            return valid, f"{name} 值序列={values}"
        if kind == "range":
            low, high = params["minimum"], params["maximum"]
            valid = all(isinstance(value, (int, float)) and low <= value <= high for value in values)
            return valid, f"{name} 值序列需在 [{low}, {high}]"
        if kind == "checksum":
            return _check_checksum(parsed, ctx, params, values)
        return False, f"不支持的约束类型：{kind}"
    return check


def _checksum_value(data: bytes, algo: str, width: int) -> int:
    """Calculate one supported checksum algorithm."""
    import binascii
    import zlib

    if algo == "crc32":
        return zlib.crc32(data) & 0xFFFFFFFF
    if algo == "crc16":
        return binascii.crc_hqx(data, 0xFFFF)
    if algo == "adler32":
        return zlib.adler32(data) & 0xFFFFFFFF
    return sum(data) & ((1 << (width * 8)) - 1)


def _check_checksum(parsed: dict[str, Any], ctx: dict[str, Any],
                    params: dict[str, Any], values: list[Any]) -> tuple[bool, str]:
    """Check checksum node configuration and sample bytes against the DSL."""
    name = params["field"]
    data = ctx.get("data", b"")
    nodes = _field_nodes(parsed, name)
    if not nodes:
        return False, f"未找到校验和字段 {name}"
    size = _record_size(ctx.get("spec"))
    for node in nodes:
        node_params = node.get("params", {})
        start = params["cover_start"]
        end = params["cover_end"]
        record_base = (node["offset"] - (params.get("offset", 0))) if size else 0
        if size:
            record_base = (node["offset"] // size) * size
        absolute_start, absolute_end = record_base + start, record_base + end
        actual_algo = str(node_params.get("algo", "")).lower()
        if actual_algo != params["algo"] or node_params.get("cover_start") != start or \
                node_params.get("cover_end") != end:
            return False, f"{name} 的校验算法或覆盖范围与契约不一致"
        if absolute_end > len(data) or absolute_start < 0:
            return False, f"{name} 的覆盖范围超出样本"
        width = node_params.get("width")
        if not isinstance(width, int) or node["offset"] + width > len(data):
            return False, f"{name} 的校验和字段宽度无效"
        endian = node_params.get("endian", "be")
        stored = int.from_bytes(data[node["offset"]:node["offset"] + width],
                                "little" if endian == "le" else "big")
        expected = _checksum_value(data[absolute_start:absolute_end], params["algo"], width)
        if stored != expected:
            return False, f"{name} 存储值 {stored}，重算值 {expected}"
    return True, f"{name} 校验算法与覆盖范围匹配"


def _check_length_consistency(parsed: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
    """Check that every LengthPrefixed node's value matches its payload size."""
    data = ctx.get("data", b"")
    trace = parsed.get("trace", [])
    entries: dict[str, dict[str, Any]] = {}
    for event in trace:
        key = event.get("path", "")
        if event.get("event") == "enter" and event.get("kind") == "LengthPrefixed":
            entries[key] = event
        elif event.get("event") == "exit" and key in entries and event.get("kind") == "LengthPrefixed":
            entry = entries.pop(key)
            start = entry["offset"]
            params = entry.get("params", {})
            width = params["length_width"]
            endian = params.get("endian", "le")
            stored = int.from_bytes(data[start:start + width], "little" if endian == "le" else "big")
            payload_length = event["offset"] - start - width
            expected = payload_length + (width if params.get("includes_prefix") else 0)
            if stored != expected:
                return False, f"长度字段位于 {start}：存储 {stored}，实际应为 {expected}"
    if entries:
        return False, "长度前缀组合子没有完整退出轨迹"
    if not any(event.get("kind") == "LengthPrefixed" for event in trace):
        return False, "ParserSpec 中没有 LengthPrefixed 组合子"
    return True, "所有长度字段均与实际负载长度一致"


def evaluate_contract(contract: FunctionContract, parsed: dict[str, Any], *,
                      data: bytes, spec: Any) -> dict[str, Any]:
    """Run each compiled predicate and return a structured report."""
    if not isinstance(parsed, dict) or not isinstance(data, bytes):
        raise ContractError("Invalid parsed result or sample data", context={
            "parsed_type": type(parsed).__name__, "data_type": type(data).__name__})
    results: list[dict[str, Any]] = []
    context_base = {"data": data, "spec": spec}
    for predicate in contract.predicates:
        context = {**context_base, "predicate": predicate}
        if not parsed.get("ok", False):
            passed, detail = False, f"解析失败，无法执行谓词：{parsed.get('error', {}).get('code', 'UNKNOWN')}"
        elif predicate.name == "length_consistency":
            passed, detail = _check_length_consistency(parsed, context)
        elif predicate.name == "consumed_all":
            passed = parsed.get("consumed") == len(data)
            detail = f"consumed={parsed.get('consumed')}，input_length={len(data)}"
        else:
            passed, detail = predicate.evaluate(parsed, context)
        results.append({"name": predicate.name, "params": predicate.params,
                        "passed": passed, "detail": detail})
    passed_count = sum(item["passed"] for item in results)
    return {
        "ok": passed_count == len(results) and not contract.unverifiable,
        "status": contract.status,
        "passed": [item for item in results if item["passed"]],
        "failed": [item for item in results if not item["passed"]],
        "unverifiable": list(contract.unverifiable),
        "total": len(results),
    }


def add_standard_predicates(contract: FunctionContract) -> FunctionContract:
    """Add common length-consistency and complete-consumption checks."""
    if not any(predicate.name == "length_consistency" for predicate in contract.predicates):
        contract.predicates.append(Predicate("length_consistency", {}, _check_length_consistency))
    if not any(predicate.name == "consumed_all" for predicate in contract.predicates):
        contract.predicates.append(Predicate(
            "consumed_all", {},
            lambda parsed, ctx: (parsed.get("consumed") == len(ctx.get("data", b"")),
                                 f"consumed={parsed.get('consumed')}，input_length={len(ctx.get('data', b''))}")))
    return contract
