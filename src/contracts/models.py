"""Data types that cross domain boundaries."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CustomerEvent:
    """One record from the event stream (a Kinesis record in production)."""

    event_id: str
    kind: str  # "order" or "abandoned_cart"
    customer_id: str
    email: str
    phone: str = ""
    sms_opt_in: bool = False
    amount: float = 0.0
    items: list[str] = field(default_factory=list)
    rerank_on_gpu: bool = False
    wait_seconds: int = 45


# --- profile domain ---------------------------------------------------------


@dataclass
class ProfileUpdate:
    event: CustomerEvent


@dataclass
class ProfileResult:
    customer_id: str
    order_count: int
    lifetime_value: float
    segments: list[str]


# --- journeys domain (agent step) --------------------------------------------


@dataclass
class Offer:
    offer_id: str
    title: str


@dataclass
class AgentInput:
    event: CustomerEvent
    profile: ProfileResult
    offers: list[Offer]
    channels: list[str]


@dataclass
class MessageChoice:
    offer_id: str
    channel: str
    subject: str
    body: str
    chosen_by: str  # "mock", "bedrock", "anthropic" or "fallback"


# --- offers domain ----------------------------------------------------------


@dataclass
class ReserveRequest:
    event_id: str
    customer_id: str
    offer_id: str


@dataclass
class Reservation:
    code: str
    offer_id: str
    event_id: str


@dataclass
class SettleRequest:
    event_id: str
    code: str
    outcome: str  # "redeemed" or "released"
    reason: str


@dataclass
class Settlement:
    code: str
    status: str


# --- activation domain ------------------------------------------------------


@dataclass
class SendRequest:
    event_id: str
    customer_id: str
    channel: str
    to: str
    subject: str
    body: str
    code: str


@dataclass
class SendResult:
    message_id: str
    channel: str
    attempts: int
    ran_on: str = ""  # set by a Serverless Worker: where the send ran (beat 8 live)


@dataclass
class JourneyResult:
    event_id: str
    outcome: str  # "redeemed", "expired", "unsubscribed"
    code: str
    offer_id: str
    channel: str
