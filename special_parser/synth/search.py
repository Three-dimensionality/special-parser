"""Bounded beam ranking over generated ParserSpec candidates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from special_parser.spec.contract import FunctionContract, evaluate_contract
from special_parser.spec.parser_spec import ParserSpec
from special_parser.verify.executor import execute


class SynthesisError(Exception):
    """Structured synthesis error."""

    def __init__(self, message: str, *, code: str = "SYNTHESIS_ERROR",
                 context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.context = context or {}

    def to_dict(self) -> dict[str, Any]:
        """Return this synthesis error as JSON-compatible data."""
        return {"code": self.code, "message": str(self), "context": self.context}


@dataclass(slots=True)
class Sample:
    """Named sample bytes used in training and validation."""

    sample_id: str
    data: bytes


@dataclass(slots=True)
class CandidateEvaluation:
    """Candidate score plus one execution and contract result per sample."""

    spec: ParserSpec
    score: tuple[int, int, int, int]
    sample_results: list[dict[str, Any]]
    contract_results: list[dict[str, Any] | None]
    expression_complexity: int


def _complexity(spec: ParserSpec) -> int:
    """Count expression nodes and nontrivial configured parameters."""
    return 1 + sum(_complexity(child) for child in spec.children) + len(spec.params)


def _sample_score(parsed: dict[str, Any], data: bytes) -> int:
    """Return the input bytes consumed, including progress before a parse failure."""
    return min(int(parsed.get("consumed", 0)), len(data))


def evaluate_candidate(spec: ParserSpec, samples: Sequence[Sample],
                       contract: FunctionContract | None) -> CandidateEvaluation:
    """Execute one candidate and compute its deterministic ranking tuple."""
    results: list[dict[str, Any]] = []
    contract_results: list[dict[str, Any] | None] = []
    covered = 0
    remaining = 0
    passed_predicates = 0
    for sample in samples:
        parsed = execute(sample.data, spec, require_eof=True)
        results.append(parsed)
        remaining += len(sample.data) - _sample_score(parsed, sample.data)
        if parsed.get("ok") and parsed.get("consumed") == len(sample.data):
            covered += 1
        if contract is not None:
            report = evaluate_contract(contract, parsed, data=sample.data, spec=spec)
            contract_results.append(report)
            passed_predicates += len(report["passed"])
        else:
            contract_results.append(None)
    complexity = _complexity(spec)
    score = (covered, -remaining, passed_predicates, -complexity)
    return CandidateEvaluation(spec, score, results, contract_results, complexity)


def beam_search(candidates: Sequence[ParserSpec], samples: Sequence[Sample],
                contract: FunctionContract | None, *, beam_width: int = 8,
                rejected: set[str] | None = None) -> list[CandidateEvaluation]:
    """Score candidates and return the highest-ranked bounded beam."""
    if beam_width < 1:
        raise SynthesisError("beam_width must be positive", code="INVALID_SEARCH_CONFIG")
    rejected_keys = rejected or set()
    evaluations: list[CandidateEvaluation] = []
    for spec in candidates:
        key = repr(spec.to_dict())
        if key in rejected_keys:
            continue
        evaluations.append(evaluate_candidate(spec, samples, contract))
    evaluations.sort(key=lambda result: result.score, reverse=True)
    return evaluations[:beam_width]
