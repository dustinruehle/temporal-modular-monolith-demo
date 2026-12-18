"""The offer catalog the offers domain publishes as part of its contract."""

from contracts.models import Offer

OFFERS: list[Offer] = [
    Offer("FREESHIP", "Free shipping on your next order"),
    Offer("TENOFF", "10% off your next order"),
    Offer("EARLYDROP", "Early access to the next collection"),
    Offer("BUNDLE15", "15% off when you buy two or more"),
]

CHANNELS = ["email", "sms"]


def offer_ids() -> set[str]:
    return {o.offer_id for o in OFFERS}
