"""Shared execution primitives for the safe ParserSpec interpreter."""

from __future__ import annotations

from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from special_parser.spec.parser_spec import ParserSpec, SpecError


class ParserError(Exception):
    """Structured parse failure with a stable code and diagnostic context."""

    def __init__(self, message: str, *, code: str, context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.context = context or {}

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible error object."""
        return {"code": self.code, "message": str(self), "context": self.context}


@dataclass(slots=True)
class ParseResult:
    """Parsed value, absolute byte range, and named fields produced by a node."""

    value: Any
    start: int
    end: int
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EvalContext:
    """Execution limits and trace storage shared by all combinators."""

    max_input_bytes: int = 16 * 1024 * 1024
    max_depth: int = 64
    max_iterations: int = 100_000
    steps: int = 0
    base_offset: int = 0
    trace: list[dict[str, Any]] = field(default_factory=list)

    def tick(self, *, path: str, offset: int) -> None:
        """Consume one bounded parser step."""
        self.steps += 1
        if self.steps > self.max_iterations:
            raise ParserError("Parser iteration limit exceeded", code="ITERATION_LIMIT",
                              context={"path": path, "offset": offset + self.base_offset,
                                       "limit": self.max_iterations})


Handler = Callable[[ParserSpec, bytes, int, EvalContext, str, int], ParseResult]
_HANDLERS: dict[str, Handler] = {}
_ACTIVE_OFFSET_BASE: ContextVar[int] = ContextVar("parser_offset_base", default=0)


@contextmanager
def offset_scope(context: EvalContext, base: int) -> Iterator[None]:
    """Make offsets inside a bounded child view absolute in diagnostics."""
    previous_base = context.base_offset
    context.base_offset = previous_base + base
    token = _ACTIVE_OFFSET_BASE.set(context.base_offset)
    try:
        yield
    finally:
        _ACTIVE_OFFSET_BASE.reset(token)
        context.base_offset = previous_base


def register(kind: str) -> Callable[[Handler], Handler]:
    """Register a built-in handler for one closed-set ParserSpec kind."""
    def decorate(handler: Handler) -> Handler:
        _HANDLERS[kind] = handler
        return handler
    return decorate


def fail(code: str, message: str, *, path: str, offset: int, **extra: Any) -> ParserError:
    """Create a parser error with a consistent location."""
    return ParserError(message, code=code,
                       context={"path": path, "offset": offset + _ACTIVE_OFFSET_BASE.get(), **extra})


def require(data: bytes, offset: int, size: int, *, path: str) -> None:
    """Ensure a requested byte range is present and non-negative."""
    if size < 0:
        raise fail("INVALID_LENGTH", "Length cannot be negative", path=path, offset=offset, length=size)
    if offset < 0 or offset + size > len(data):
        raise fail("TRUNCATED_INPUT", "Input ended before the requested field", path=path,
                   offset=offset, needed=size, available=max(0, len(data) - offset))


def child(spec: ParserSpec, index: int, data: bytes, offset: int, context: EvalContext,
          path: str, depth: int) -> ParseResult:
    """Parse one child node and produce a stable child path."""
    return parse_node(spec.children[index], data, offset, context, f"{path}/{index}", depth + 1)


def parse_node(spec: ParserSpec, data: bytes, offset: int, context: EvalContext,
               path: str = "root", depth: int = 1) -> ParseResult:
    """Execute a ParserSpec node using only registered deterministic handlers."""
    if depth > context.max_depth:
        raise fail("DEPTH_LIMIT", "Parser nesting limit exceeded", path=path, offset=offset,
                   limit=context.max_depth)
    if offset < 0 or offset > len(data):
        raise fail("INVALID_OFFSET", "Parser offset is outside the input", path=path, offset=offset)
    context.tick(path=path, offset=offset)
    handler = _HANDLERS.get(spec.kind)
    if handler is None:
        raise fail("UNKNOWN_KIND", "No built-in handler exists for parser kind", path=path,
                   offset=offset, kind=spec.kind)
    token = _ACTIVE_OFFSET_BASE.set(context.base_offset)
    trace_node = {"event": "enter", "kind": spec.kind, "path": path,
                  "offset": offset + context.base_offset}
    if isinstance(spec.params.get("name"), str):
        trace_node["name"] = spec.params["name"]
    trace_node["params"] = {
        key: spec.params[key] for key in ("width", "length", "endian", "signed", "encoding", "algo",
                                          "cover_start", "cover_end", "length_width",
                                          "record_size", "includes_prefix")
        if key in spec.params
    }
    context.trace.append(trace_node)
    try:
        result = handler(spec, data, offset, context, path, depth)
        name = spec.params.get("name")
        if isinstance(name, str) and name:
            result.fields = {**result.fields, name: result.value}
        context.trace.append({"event": "exit", "kind": spec.kind, "path": path,
                              "offset": result.end + context.base_offset, "consumed": result.end - offset})
        return result
    except ParserError as error:
        context.trace.append({"event": "error", "kind": spec.kind, "path": path,
                              "offset": error.context.get("offset", offset), "code": error.code})
        raise
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        wrapped = fail("INVALID_SPEC", "Invalid parameters for parser node", path=path,
                       offset=offset, kind=spec.kind, reason=str(error))
        context.trace.append({"event": "error", "kind": spec.kind, "path": path,
                              "offset": wrapped.context["offset"], "code": wrapped.code})
        raise wrapped from error
    finally:
        _ACTIVE_OFFSET_BASE.reset(token)


def validate_tree(spec: ParserSpec) -> None:
    """Validate a ParserSpec and translate shape failures to ParserError."""
    try:
        spec.validate()
    except SpecError as error:
        raise ParserError(str(error), code=error.code, context=error.context) from error
