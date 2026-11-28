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
from special_parser.synth.cegis import SynthesisConfig, load_samples, synthesize
from special_parser.synth.search import SynthesisError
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


def _emit(value: dict[str, Any], as_json: bool, language: str = "zh") -> None:
    """Write one result to stdout in JSON or concise human-readable form."""
    if as_json:
        print(json.dumps(_json_safe(value), ensure_ascii=False, indent=2))
    elif value.get("contract") and not value["contract"]["ok"]:
        print("Contract validation failed" if language == "en" else "契约验证未通过")
        for item in value["contract"]["failed"]:
            print(f"- {item['name']}: {item['detail']}")
    elif value.get("ok"):
        if language == "en":
            print(f"Parse succeeded: consumed {value['consumed']}/{value['input_length']} bytes")
        else:
            print(f"解析成功：消耗 {value['consumed']}/{value['input_length']} 字节")
        print(json.dumps(_json_safe(value.get("value")), ensure_ascii=False, indent=2))
    else:
        error = value.get("error", {})
        if language == "en":
            print(f"Parse failed [{error.get('code', 'ERROR')}]: {error.get('message', 'unknown error')}")
        else:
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
        _emit(result, args.json, args.lang)
        return 0 if result["ok"] else 2
    except (OSError, UnicodeError, json.JSONDecodeError, SpecError, ParserError, ContractError) as error:
        if isinstance(error, (SpecError, ParserError, ContractError)):
            payload = {"ok": False, "error": {"code": error.code, "message": str(error),
                                                "context": error.context}}
        else:
            payload = {"ok": False, "error": {"code": "INPUT_ERROR", "message": str(error), "context": {}}}
        _emit(payload, args.json, args.lang)
        return 2


def _synthesize(args: argparse.Namespace) -> int:
    """Run deterministic inference, beam search, and CEGIS over sample files."""
    try:
        contract = None
        if args.contract:
            contract = parse_contract(Path(args.contract).read_text(encoding="utf-8"))
        config = SynthesisConfig(beam_width=args.beam_width, max_iterations=args.max_iterations)
        samples = load_samples(args.samples_dir, config)
        report = synthesize(samples, contract, config=config)
        output_dir = Path(args.out)
        output_dir.mkdir(parents=True, exist_ok=True)
        report_path = output_dir / "synthesis_report.json"
        if report.get("parser_spec") is not None:
            spec_path = output_dir / "parser_spec.json"
            spec_path.write_text(json.dumps(report["parser_spec"], ensure_ascii=False, indent=2),
                                 encoding="utf-8")
            report["parser_spec_path"] = str(spec_path)
        report["report_path"] = str(report_path)
        report_path.write_text(json.dumps(_json_safe(report), ensure_ascii=False, indent=2),
                               encoding="utf-8")
        if args.json:
            _emit(report, True, args.lang)
        elif report["ok"]:
            message = (f"Synthesis succeeded: {report['candidate_count']} candidates, "
                       f"{report['iterations']} iterations"
                       if args.lang == "en" else
                       f"合成成功：{report['candidate_count']} 个候选，{report['iterations']} 次迭代")
            print(message)
            print(f"ParserSpec: {report.get('parser_spec_path', '-')}")
            print(f"Report: {report_path}")
        else:
            print("Synthesis failed" if args.lang == "en" else "合成失败")
            print(f"Report: {report_path}")
            if report.get("failed_predicates"):
                print(json.dumps(report["failed_predicates"][-3:], ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 2
    except (OSError, UnicodeError, ContractError, SynthesisError) as error:
        payload = {"ok": False, "error": {
            "code": getattr(error, "code", "INPUT_ERROR"),
            "message": str(error),
            "context": getattr(error, "context", {}),
        }}
        _emit(payload, args.json, args.lang)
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
    analyze.add_argument("--lang", choices=("zh", "en"), default="zh",
                         help="human-readable output language")
    analyze.set_defaults(handler=_analyze)

    synth = commands.add_parser("synth", help="synthesize a parser from sample files")
    synth.add_argument("--samples-dir", required=True, help="directory containing format samples")
    synth.add_argument("--contract", help="optional function-contract DSL")
    synth.add_argument("--out", default="synthesis-output", help="directory for ParserSpec and report")
    synth.add_argument("--beam-width", type=int, default=8)
    synth.add_argument("--max-iterations", type=int, default=32)
    synth.add_argument("--json", action="store_true", help="emit JSON report")
    synth.add_argument("--lang", choices=("zh", "en"), default="zh",
                       help="human-readable output language")
    synth.set_defaults(handler=_synthesize)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return its process exit code."""
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)
