"""Structured counterexamples returned by synthesis validation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class Counterexample:
    """A sample and trace location that disproves one parser candidate."""

    sample_id: str
    failed_predicate: str
    trace: list[dict[str, Any]]
    suspected_subtree_path: str
    suggested_fix: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this counterexample as JSON-compatible data."""
        return asdict(self)
