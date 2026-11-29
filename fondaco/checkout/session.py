"""The session machine (SC5). A CheckoutSession owns the live browser, the
resume_token, and the expiry across the human handoff. The flow pauses at
NEEDS_APPROVAL, stashes the post-approval continuation, and hands the agent a
resume_token. resume_after_approval(token) runs the continuation — unless the
session expired first, in which case the caller gets EXPIRED -> restart.
"""
from __future__ import annotations

import time
import uuid
from typing import Awaitable, Callable, Optional, Protocol

from ..driver.base import BaseBrowserDriver
from .contract import CheckoutResult

DEFAULT_APPROVAL_TTL_MS = 15 * 60 * 1000


class Clock(Protocol):
    def now(self) -> int:
        """Current time in epoch milliseconds."""
        ...


class SystemClock:
    def now(self) -> int:
        return int(time.time() * 1000)


class SessionExpiredError(Exception):
    def __init__(self, session_id: str) -> None:
        super().__init__(f"checkout session {session_id} expired before approval")
        self.session_id = session_id


Continuation = Callable[[], Awaitable[CheckoutResult]]


class CheckoutSession:
    def __init__(
        self,
        driver: BaseBrowserDriver,
        *,
        id: Optional[str] = None,
        clock: Optional[Clock] = None,
        gen_token: Optional[Callable[[], str]] = None,
    ) -> None:
        self.driver = driver
        self.id = id or str(uuid.uuid4())
        self.state = "running"  # running | awaiting_approval | resumed | closed
        self.resume_token: Optional[str] = None
        self.expires_at: Optional[int] = None
        self.idempotency_key: Optional[str] = None
        self._clock = clock or SystemClock()
        self._gen_token = gen_token or (lambda: str(uuid.uuid4()))
        self._continuation: Optional[Continuation] = None

    def await_approval(self, ttl_ms: int, continuation: Continuation) -> tuple[str, int]:
        if self.state != "running":
            raise RuntimeError(f"cannot await_approval from state '{self.state}'")
        self.resume_token = self._gen_token()
        self.expires_at = self._clock.now() + (ttl_ms if ttl_ms > 0 else DEFAULT_APPROVAL_TTL_MS)
        self._continuation = continuation
        self.state = "awaiting_approval"
        return self.resume_token, self.expires_at

    def is_expired(self) -> bool:
        return self.expires_at is not None and self._clock.now() >= self.expires_at

    async def resume(self) -> CheckoutResult:
        if self.state != "awaiting_approval":
            raise RuntimeError(f"cannot resume from state '{self.state}'")
        if self.is_expired():
            self.state = "closed"
            raise SessionExpiredError(self.id)
        self.state = "resumed"
        assert self._continuation is not None
        return await self._continuation()

    async def close(self) -> None:
        if self.state == "closed":
            return
        self.state = "closed"
        self._continuation = None
        await self.driver.close()


class SessionRegistry:
    """Maps resume_token -> session for resume_after_approval lookups."""

    def __init__(self) -> None:
        self._by_token: dict[str, CheckoutSession] = {}

    def register(self, session: CheckoutSession) -> None:
        if not session.resume_token:
            raise RuntimeError("session has no resume_token to register")
        self._by_token[session.resume_token] = session

    def get(self, resume_token: str) -> Optional[CheckoutSession]:
        return self._by_token.get(resume_token)

    def delete(self, resume_token: str) -> None:
        self._by_token.pop(resume_token, None)
