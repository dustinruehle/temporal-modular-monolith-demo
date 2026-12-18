from contracts.catalog import OFFERS
from contracts.models import AgentInput, ProfileResult
from domains.journeys.agent import check, mock_choice
from domains.profile.activities import segments_for
from infra.events import make_event


def _input(kind="order", segments=None, channels=("email", "sms")):
    event = make_event(kind, "C-1001")
    profile = ProfileResult("C-1001", 1, 128.0, segments or ["first_order"])
    return AgentInput(event=event, profile=profile, offers=OFFERS, channels=list(channels))


def test_mock_choice_passes_the_guardrail():
    for seg in (["cart_abandoner"], ["high_value"], ["first_order"], ["repeat_buyer"]):
        inp = _input(segments=seg)
        assert check(mock_choice(inp), inp) == []


def test_guardrail_rejects_unknown_offer_and_channel():
    inp = _input(channels=["email"])
    raw = {"offer_id": "FIFTYOFF", "channel": "sms", "subject": "Hi", "body": "Use {code}"}
    problems = check(raw, inp)
    assert any("FIFTYOFF" in p for p in problems)
    assert any("sms" in p for p in problems)


def test_guardrail_requires_code_placeholder():
    inp = _input()
    raw = {"offer_id": "TENOFF", "channel": "email", "subject": "Hi", "body": "No code here"}
    assert check(raw, inp)


def test_segments():
    order = make_event("order", "C-1001", amount=250)
    assert segments_for(order, 1, 250) == ["first_order", "high_value", "sms_opt_in"]
    cart = make_event("abandoned_cart", "C-1002")
    assert segments_for(cart, 0, 0) == ["cart_abandoner"]
