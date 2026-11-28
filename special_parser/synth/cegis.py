"""Counterexample-guided parser synthesis loop."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from special_parser.infer.atoms import infer_atoms
from special_parser.infer.candidates import generate_candidates
from special_parser.spec.contract import FunctionContract, evaluate_contract
from special_parser.spec.parser_spec import ParserSpec
from special_parser.synth.counterexample import Counterexample
from special_parser.synth.search import CandidateEvaluation, Sample, SynthesisError, beam_search
from special_parser.verify.executor import execute

MAX_SAMPLES = 256
MAX_SAMPLE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024


@dataclass(slots=True)
class SynthesisConfig:
    """Hard bounds for automatic candidate search and validation."""

    beam_width: int = 8
    max_iterations: int = 32
    max_samples: int = MAX_SAMPLES
    max_sample_bytes: int = MAX_SAMPLE_BYTES
    max_total_bytes: int = MAX_TOTAL_BYTES


def load_samples(directory: str | Path, config: SynthesisConfig | None = None) -> list[Sample]:
    """Load sorted regular files from a sample directory under size limits."""
    settings = config or SynthesisConfig()
    root = Path(directory)
    if not root.is_dir():
        raise SynthesisError("Sample directory does not exist", code="SAMPLES_DIR_NOT_FOUND",
                             context={"path": str(root)})
    files = sorted((path for path in root.iterdir() if path.is_file()), key=lambda path: path.name.casefold())
    if not files:
        raise SynthesisError("No sample files found", code="NO_SAMPLES", context={"path": str(root)})
    if len(files) > settings.max_samples:
        raise SynthesisError("Sample count exceeds configured limit", code="SAMPLE_COUNT_LIMIT",
                             context={"count": len(files), "limit": settings.max_samples})
    samples: list[Sample] = []
    total = 0
    for path in files:
        try:
            data = path.read_bytes()
        except OSError as error:
            raise SynthesisError("Could not read sample file", code="SAMPLE_READ_ERROR",
                                 context={"path": str(path), "reason": str(error)}) from error
        if len(data) > settings.max_sample_bytes:
            raise SynthesisError("Sample exceeds configured size limit", code="SAMPLE_SIZE_LIMIT",
                                 context={"path": str(path), "length": len(data),
                                          "limit": settings.max_sample_bytes})
        total += len(data)
        if total > settings.max_total_bytes:
            raise SynthesisError("Combined samples exceed configured limit", code="TOTAL_SAMPLE_SIZE_LIMIT",
                                 context={"total": total, "limit": settings.max_total_bytes})
        samples.append(Sample(path.name, data))
    return samples


def _trace_excerpt(parsed: dict[str, Any], field_name: str | None = None) -> list[dict[str, Any]]:
    """Select a compact, relevant trace excerpt for failure diagnostics."""
    trace = parsed.get("trace", [])
    if field_name:
        relevant = [entry for entry in trace if entry.get("name") == field_name]
        if relevant:
            return relevant[:8]
    return trace[-8:]


def _counterexample(sample: Sample, parsed: dict[str, Any],
                    contract_result: dict[str, Any] | None) -> Counterexample:
    """Extract the first concrete failure and likely subtree path."""
    if contract_result and contract_result["failed"]:
        predicate = contract_result["failed"][0]
        name = predicate["name"]
        field_name = predicate.get("params", {}).get("field")
        trace = _trace_excerpt(parsed, field_name)
        path = next((entry.get("path", "root") for entry in trace
                     if entry.get("name") == field_name), "root")
        suggestion = f"检查字段 {field_name} 的偏移、宽度、端序或约束假设" if field_name else \
            "检查记录边界、组合子类型和端序参数"
        return Counterexample(sample.sample_id, name, trace, str(path), suggestion)
    if contract_result and contract_result["unverifiable"]:
        return Counterexample(
            sample.sample_id, "unverifiable_contract", _trace_excerpt(parsed), "root",
            "将无法识别的契约行改写为支持的 DSL 谓词")
    error = parsed.get("error", {})
    trace = _trace_excerpt(parsed)
    path = str(error.get("context", {}).get("path", "root"))
    return Counterexample(sample.sample_id, str(error.get("code", "STRUCTURE")),
                          trace, path, "检查样本结构边界以及解析器是否完整消费输入")


def _passes(candidate: CandidateEvaluation, expected_samples: Sequence[Sample]) -> bool:
    """Check complete sample coverage and all compiled predicates."""
    if len(candidate.sample_results) != len(expected_samples):
        return False
    for parsed, contract_report, sample in zip(candidate.sample_results,
                                               candidate.contract_results, expected_samples):
        if not parsed.get("ok") or parsed.get("consumed") != len(sample.data):
            return False
        if contract_report is not None and not contract_report["ok"]:
            return False
    return True


def _mutation_check(spec: ParserSpec, samples: Sequence[Sample]) -> list[dict[str, Any]]:
    """Run bounded truncation mutations and report structured parser outcomes."""
    results: list[dict[str, Any]] = []
    for sample in samples:
        if not sample.data:
            continue
        mutated = sample.data[:-1]
        parsed = execute(mutated, spec, require_eof=True)
        results.append({
            "sample_id": sample.sample_id,
            "mutation": "truncate_last_byte",
            "handled": isinstance(parsed, dict) and isinstance(parsed.get("ok"), bool),
            "result": "parsed" if parsed.get("ok") else parsed.get("error", {}).get("code", "ERROR"),
        })
    return results


def synthesize(samples: Sequence[Sample], contract: FunctionContract | None = None,
               *, config: SynthesisConfig | None = None) -> dict[str, Any]:
    """Synthesize and validate a ParserSpec against samples and optional contract."""
    settings = config or SynthesisConfig()
    if not samples:
        raise SynthesisError("At least one sample is required", code="NO_SAMPLES")
    if len(samples) > settings.max_samples:
        raise SynthesisError("Sample count exceeds configured limit", code="SAMPLE_COUNT_LIMIT")
    total = 0
    for sample in samples:
        if not isinstance(sample.data, bytes):
            raise SynthesisError("Sample data must be bytes", code="INVALID_SAMPLE",
                                 context={"sample_id": sample.sample_id})
        if len(sample.data) > settings.max_sample_bytes:
            raise SynthesisError("Sample exceeds configured size limit", code="SAMPLE_SIZE_LIMIT",
                                 context={"sample_id": sample.sample_id, "length": len(sample.data)})
        total += len(sample.data)
    if total > settings.max_total_bytes:
        raise SynthesisError("Combined samples exceed configured limit", code="TOTAL_SAMPLE_SIZE_LIMIT",
                             context={"total": total, "limit": settings.max_total_bytes})
    if settings.max_iterations < 1:
        raise SynthesisError("max_iterations must be positive", code="INVALID_SEARCH_CONFIG")

    training = list(samples[:-1]) if len(samples) > 1 else list(samples)
    holdout = list(samples[-1:]) if len(samples) > 1 else list(samples)
    training_data = [sample.data for sample in training]
    atoms = infer_atoms(training_data, contract)
    candidates = generate_candidates(atoms, contract, training_data)
    if not candidates:
        raise SynthesisError("No parser candidates could be generated", code="NO_CANDIDATES",
                             context={"notes": atoms.notes})

    rejected: set[str] = set()
    counterexamples: list[Counterexample] = []
    failures: list[dict[str, Any]] = []
    best: CandidateEvaluation | None = None
    chosen: CandidateEvaluation | None = None
    iterations = 0

    for iterations in range(1, settings.max_iterations + 1):
        beam = beam_search(candidates, training, contract, beam_width=settings.beam_width,
                           rejected=rejected)
        if not beam:
            break
        best = beam[0]
        attempted = False
        for candidate in beam:
            candidate_key = repr(candidate.spec.to_dict())
            rejected.add(candidate_key)
            attempted = True
            failing_index = next((index for index, parsed in enumerate(candidate.sample_results)
                                  if not _passes(
                                      CandidateEvaluation(candidate.spec, candidate.score,
                                                          [parsed], [candidate.contract_results[index]],
                                                          candidate.expression_complexity),
                                      [training[index]])), None)
            if failing_index is not None:
                sample = training[failing_index]
                parsed = candidate.sample_results[failing_index]
                report = candidate.contract_results[failing_index]
                counterexample = _counterexample(sample, parsed, report)
                counterexamples.append(counterexample)
                failures.append({
                    "sample_id": sample.sample_id,
                    "failed_predicate": counterexample.failed_predicate,
                    "detail": next((item["detail"] for item in report["failed"]),
                                   "; ".join(report["unverifiable"]))
                    if report else parsed.get("error", {}).get("message", "parse failed"),
                    "suspected_subtree_path": counterexample.suspected_subtree_path,
                    "trace": counterexample.trace,
                })
                continue
            full_results = [
                (sample, execute(sample.data, candidate.spec, require_eof=True))
                for sample in holdout
            ]
            holdout_failure = next(((sample, parsed) for sample, parsed in full_results
                                    if not parsed.get("ok") or parsed.get("consumed") != len(sample.data)), None)
            if holdout_failure:
                sample, parsed = holdout_failure
                counterexample = _counterexample(sample, parsed, None)
                counterexamples.append(counterexample)
                failures.append({"sample_id": sample.sample_id, "failed_predicate": "holdout_parse",
                                 "detail": parsed.get("error", {}).get("message", "incomplete consumption"),
                                 "suspected_subtree_path": counterexample.suspected_subtree_path,
                                 "trace": counterexample.trace})
                continue
            if contract is not None:
                holdout_contract = [
                    (sample, parsed, evaluate_contract(contract, parsed, data=sample.data,
                                                       spec=candidate.spec))
                    for sample, parsed in full_results
                ]
                contract_failure = next(((sample, parsed, result)
                                         for sample, parsed, result in holdout_contract
                                         if not result["ok"]), None)
                if contract_failure:
                    sample, parsed, report = contract_failure
                    counterexample = _counterexample(sample, parsed, report)
                    counterexamples.append(counterexample)
                    failures.append({
                        "sample_id": sample.sample_id,
                        "failed_predicate": report["failed"][0]["name"] if report["failed"] else "unverifiable",
                        "detail": report["failed"][0]["detail"] if report["failed"] else
                        "contract contains unverifiable rows",
                        "suspected_subtree_path": counterexample.suspected_subtree_path,
                        "trace": counterexample.trace,
                    })
                    continue
            chosen = candidate
            break
        if chosen is not None:
            break
        if not attempted:
            break

    if chosen is None:
        failure_reports = failures[-16:]
        return {
            "ok": False,
            "status": "failed",
            "iterations": iterations,
            "candidate_count": len(candidates),
            "atoms": _atoms_report(atoms),
            "parser_spec": None,
            "counterexamples": [item.to_dict() for item in counterexamples[-16:]],
            "passed_predicates": [],
            "failed_predicates": failure_reports,
            "failed_samples": sorted({item["sample_id"] for item in failure_reports}),
            "trace_excerpt": failure_reports[-1]["trace"] if failure_reports else [],
            "suggested_human_intervention": _intervention_suggestions(failure_reports, contract),
        }

    final_results: list[dict[str, Any]] = []
    passed_predicates: list[dict[str, Any]] = []
    failed_predicates: list[dict[str, Any]] = []
    for sample in samples:
        parsed = execute(sample.data, chosen.spec, require_eof=True)
        contract_report = evaluate_contract(contract, parsed, data=sample.data, spec=chosen.spec) \
            if contract else None
        final_results.append({"sample_id": sample.sample_id, "parsed": parsed,
                              "contract": contract_report})
        if contract_report:
            passed_predicates.extend({"sample_id": sample.sample_id, **item}
                                     for item in contract_report["passed"])
            failed_predicates.extend({"sample_id": sample.sample_id, **item}
                                     for item in contract_report["failed"])
    mutations = _mutation_check(chosen.spec, samples)
    mutation_safe = all(item["handled"] for item in mutations)
    validation_passed = all(
        item["parsed"].get("ok") and item["parsed"].get("consumed") == len(
            next(sample.data for sample in samples if sample.sample_id == item["sample_id"]))
        and (item["contract"] is None or item["contract"]["ok"])
        for item in final_results
    )
    success = validation_passed and mutation_safe and not failed_predicates
    return {
        "ok": success,
        "status": "verified" if contract else "structure_only",
        "iterations": iterations,
        "candidate_count": len(candidates),
        "score": list(chosen.score),
        "atoms": _atoms_report(atoms),
        "parser_spec": chosen.spec.to_dict(),
        "sample_results": final_results,
        "passed_predicates": passed_predicates,
        "failed_predicates": failed_predicates,
        "failed_samples": [] if success else sorted({item["sample_id"] for item in failures}),
        "counterexamples": [item.to_dict() for item in counterexamples[-16:]],
        "mutation_tests": mutations,
        "trace_excerpt": next((item["parsed"]["trace"][-8:] for item in final_results
                               if item["parsed"].get("trace")), []),
        "suggested_human_intervention": [] if success else
        _intervention_suggestions(failures, contract),
    }


def _atoms_report(atoms: Any) -> dict[str, Any]:
    """Convert atom inference into JSON-friendly values."""
    return {
        "sample_count": atoms.sample_count,
        "sample_lengths": atoms.sample_lengths,
        "record_sizes": atoms.record_sizes,
        "delimiters_hex": [delimiter.hex() for delimiter in atoms.delimiters],
        "length_prefixes": [{"width": item.width, "endian": item.endian}
                             for item in atoms.length_prefixes],
        "tlv_shapes": [{"tag_width": item.tag_width, "length_width": item.length_width,
                        "endian": item.endian} for item in atoms.tlv_shapes],
        "checksum_offsets": atoms.checksum_offsets,
        "notes": atoms.notes,
    }


def _intervention_suggestions(failures: list[dict[str, Any]],
                              contract: FunctionContract | None) -> list[str]:
    """Provide concrete next steps based on synthesis diagnostics."""
    suggestions: list[str] = []
    failed_names = {item["failed_predicate"] for item in failures}
    if any("monotonic" in name for name in failed_names):
        suggestions.append("检查输入样本中的单调字段；若样本本身违反契约，请移除或修正该样本。")
    if any("checksum" in name or "CHECKSUM" in name for name in failed_names):
        suggestions.append("确认校验算法、覆盖区间、校验字段偏移和端序。")
    if any("record" in name or "TRUNCATED" in name or "STRUCTURE" in name for name in failed_names):
        suggestions.append("补充至少两个完整记录样本，并明确记录边界及字段布局。")
    if contract and contract.unverifiable:
        suggestions.append("将无法识别的契约行改写为支持的 DSL 谓词。")
    if not suggestions:
        suggestions.append("检查字段偏移、长度、端序以及未覆盖的格式结构，并补充代表性样本。")
    return suggestions
