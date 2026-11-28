"""Command-line interface for running a hand-authored ParserSpec."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Sequence

from special_parser.combinators.base import ParserError
from special_parser.spec.contract import ContractError, evaluate_contract, parse_contract
from special_parser.spec.parser_spec import ParserSpec, SpecError
from special_parser.verify.executor import execute

logger = logging.getLogger(__name__)


def _json_safe(value: Any) -> Any:
    """Convert parser values to JSON-compatible representations."""
    if isinstance(value, bytes):
        return {"hex": value.hex(), "length": len(value)}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return value


def _emit(value: dict[str, Any], as_json: bool) -> None:
    """Write one result to stdout in JSON or concise human-readable form."""
    if as_json:
        print(json.dumps(_json_safe(value), ensure_ascii=False, indent=2))
    elif value.get("contract") and not value["contract"]["ok"]:
        print("契约验证未通过")
        for item in value["contract"]["failed"]:
            print(f"- {item['name']}: {item['detail']}")
    elif value.get("ok"):
        print(f"解析成功：消耗 {value['consumed']}/{value['input_length']} 字节")
        print(json.dumps(_json_safe(value.get("value")), ensure_ascii=False, indent=2))
    else:
        error = value.get("error", {})
        print(f"解析失败 [{error.get('code', 'ERROR')}]：{error.get('message', 'unknown error')}")
        print(json.dumps(error.get("context", {}), ensure_ascii=False, indent=2))


def _analyze(args: argparse.Namespace) -> int:
    """Read the input and specification, then execute the parser."""
    try:
        file_path = Path(args.file)
        spec_path = Path(args.spec)
        data = file_path.read_bytes()
        spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
        spec = ParserSpec.from_dict(spec_data)
        result = execute(data, spec, max_input_bytes=args.max_input_bytes,
                         max_depth=args.max_depth, max_iterations=args.max_iterations,
                         require_eof=args.require_eof)
        if args.contract:
            contract_text = Path(args.contract).read_text(encoding="utf-8")
            contract = parse_contract(contract_text)
            result["contract"] = evaluate_contract(contract, result, data=data, spec=spec)
            if not result["contract"]["ok"]:
                result["ok"] = False
        _emit(result, args.json)
        return 0 if result["ok"] else 2
    except (OSError, UnicodeError, json.JSONDecodeError, SpecError, ParserError, ContractError) as error:
        if isinstance(error, (SpecError, ParserError, ContractError)):
            payload = {"ok": False, "error": {"code": error.code, "message": str(error),
                                                "context": error.context}}
        else:
            payload = {"ok": False, "error": {"code": "INPUT_ERROR", "message": str(error), "context": {}}}
        _emit(payload, args.json)
        return 2


def build_parser() -> argparse.ArgumentParser:
    """Create the stage-one CLI parser."""
    parser = argparse.ArgumentParser(prog="special_parser", description="Deterministic sample parser")
    commands = parser.add_subparsers(dest="command", required=True)
    analyze = commands.add_parser("analyze", help="parse one file using a JSON ParserSpec")
    analyze.add_argument("--file", required=True, help="sample file to parse")
    analyze.add_argument("--spec", required=True, help="JSON ParserSpec file")
    analyze.add_argument("--contract", help="optional text contract DSL")
    analyze.add_argument("--json", action="store_true", help="emit JSON")
    analyze.add_argument("--require-eof", action="store_true", help="fail if bytes remain")
    analyze.add_argument("--max-input-bytes", type=int, default=16 * 1024 * 1024)
    analyze.add_argument("--max-depth", type=int, default=64)
    analyze.add_argument("--max-iterations", type=int, default=100_000)
    analyze.set_defaults(handler=_analyze)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return its process exit code."""
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)
