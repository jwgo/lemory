"""Second-brain features: today/briefing, capture & inbox, spaced review,
memory inspector, graph JSON, mentions, the agent's-eye note view.

Domain code on the engine side of the architecture boundary: interfaces reach
it only through `Engine` verbs (tests/test_architecture.py), and nothing here
imports an interface. Every feature writes plain Markdown into the user's
vault; the database only holds derived state (review schedule, counters).
"""

from __future__ import annotations


class BrainError(ValueError):
    """A user-facing failure with an HTTP-ish status. Subclasses ValueError so
    every existing `except ValueError` path (CLI, MCP) keeps working; the HTTP
    layer reads `.status` without importing this package."""

    status = 400


class NotFound(BrainError):
    status = 404


class Conflict(BrainError):
    status = 409


class TooLarge(BrainError):
    status = 413


class Unsupported(BrainError):
    status = 415
