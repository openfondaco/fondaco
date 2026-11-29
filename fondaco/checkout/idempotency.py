"""Idempotency (SC2). A checkout() call records its result under the caller's
idempotency_key. A repeated call with the same key returns the stored result
verbatim — it never drives the browser a second time, so it can never produce a
second order. Pending (NEEDS_APPROVAL/NEEDS_MANUAL) states replay with the SAME
resume_token, so a retrying agent resumes rather than restarts.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from .contract import CheckoutResult


@dataclass
class IdempotencyRecord:
    result: CheckoutResult
    session_id: Optional[str] = None


class IdempotencyStore(Protocol):
    def get(self, key: str) -> Optional[IdempotencyRecord]: ...
    def set(self, key: str, record: IdempotencyRecord) -> None: ...
    def delete(self, key: str) -> None: ...


class InMemoryIdempotencyStore:
    """Process-local store. Sufficient for v1 (one host, one process)."""

    def __init__(self) -> None:
        self._map: dict[str, IdempotencyRecord] = {}

    def get(self, key: str) -> Optional[IdempotencyRecord]:
        return self._map.get(key)

    def set(self, key: str, record: IdempotencyRecord) -> None:
        self._map[key] = record

    def delete(self, key: str) -> None:
        self._map.pop(key, None)
