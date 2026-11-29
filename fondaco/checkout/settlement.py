"""Settlement != DOM "placed" (SC6). We report paid ONLY on an explicit
settlement signal; every other signal is a non-success the agent must handle.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Union

from ..driver.base import SettlementSignal


@dataclass
class SettledOutcome:
    reference: str
    kind: Literal["settled"] = "settled"


@dataclass
class UnconfirmedOutcome:
    reason: str
    kind: Literal["unconfirmed"] = "unconfirmed"


@dataclass
class CvvRequiredOutcome:
    kind: Literal["cvv_required"] = "cvv_required"


@dataclass
class FraudHoldOutcome:
    kind: Literal["fraud_hold"] = "fraud_hold"


@dataclass
class ChallengeOutcome:
    challenge: Literal["3ds", "captcha", "login"]
    kind: Literal["challenge"] = "challenge"


@dataclass
class FailedOutcome:
    reason: str
    kind: Literal["failed"] = "failed"


SettlementOutcome = Union[
    SettledOutcome, UnconfirmedOutcome, CvvRequiredOutcome, FraudHoldOutcome, ChallengeOutcome, FailedOutcome
]


def interpret_settlement(signal: SettlementSignal) -> SettlementOutcome:
    """The ONLY path to a paid receipt is an explicit 'settled' with a reference.
    'placed_unconfirmed' is deliberately NOT success."""
    s = signal.status
    if s == "settled":
        return SettledOutcome(reference=signal.reference)
    if s == "placed_unconfirmed":
        return UnconfirmedOutcome(reason="DOM reported 'order placed' but no settlement signal was confirmed")
    if s == "cvv_required":
        return CvvRequiredOutcome()
    if s == "fraud_hold":
        return FraudHoldOutcome()
    if s == "challenge":
        return ChallengeOutcome(challenge=signal.kind)
    return FailedOutcome(reason=signal.reason)


def is_paid(outcome: SettlementOutcome) -> bool:
    return outcome.kind == "settled"
