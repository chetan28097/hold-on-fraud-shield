"""Report Kit: complaint fields, bank email and evidence pack built from a check."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import analyzer, main, speech
from app.config import get_settings
from app.models import Analysis, Tactic
from app.report import PaymentDetails, ReportRequest, build_kit

COURIER = Analysis(
    verdict="scam",
    scam_type="courier_parcel",
    claimed_identity="FedEx customs officer",
    channel="call",
    asks_for=["money_transfer"],
    tactics=[Tactic(name="fear_or_threat", quote="Your parcel has drugs", explanation="They scare you.")],
    summary="A fake courier caller says your parcel has drugs and asks for money.",
    links=["http://fedex-clearance.top/pay"],
    phone_numbers=["+91 98765 43210"],
)
PAID = PaymentDetails(amount="20000", transaction_id="412345678901", when="5 Dec 2026, 11:20 am",
                      bank="HDFC Bank", method="upi", scammer_account="refund.fedex@ybl")


def _field(kit, label):
    return next(f.value for f in kit.portal_fields if f.label == label)


def test_kit_without_payment_reports_the_attempt():
    kit = build_kit(ReportRequest(analysis=COURIER, message="Your parcel has drugs. Pay now."))
    assert kit.lost_money is False
    assert kit.bank_email is None
    assert _field(kit, "Sub-category") == "Fraud Call/Vishing"
    assert "+91 98765 43210" in _field(kit, "Suspect mobile number")
    assert "fedex-clearance.top" in _field(kit, "Suspect website / link")


def test_kit_with_upi_payment_has_bank_email_and_transaction_fields():
    kit = build_kit(ReportRequest(analysis=COURIER, message="Your parcel has drugs.", details=PAID))
    assert kit.lost_money is True
    assert _field(kit, "Sub-category") == "UPI Related Frauds"
    assert _field(kit, "Transaction ID / UTR") == "412345678901"
    assert _field(kit, "Fraud amount (Rs)") == "20000"
    assert "refund.fedex@ybl" in _field(kit, "Money sent to (UPI ID / account)")
    email = kit.bank_email
    assert "412345678901" in email.subject
    assert "block" in email.body.lower() and "dispute" in email.body.lower()
    assert "1930" in email.body
    query = parse_qs(urlparse(email.href).query)
    assert email.href.startswith("mailto:?")
    assert query["subject"] == [email.subject]
    assert query["body"] == [email.body]


def test_description_meets_portal_minimum_and_quotes_message():
    kit = build_kit(ReportRequest(analysis=COURIER, message="Your parcel has drugs. Pay now.", details=PAID))
    description = _field(kit, "Incident description")
    assert len(description) >= 200
    assert "FedEx customs officer" in description
    assert "Your parcel has drugs" in description
    assert "20000" in description


def test_evidence_pack_lists_every_fact():
    kit = build_kit(ReportRequest(analysis=COURIER, message="Pay now.", details=PAID))
    for fact in ("+91 98765 43210", "fedex-clearance.top", "412345678901", "HDFC Bank", "refund.fedex@ybl", "1930"):
        assert fact in kit.evidence


@pytest.mark.parametrize("method,expected", [
    ("card", "Debit/Credit Card Fraud/Sim Swap Fraud"),
    ("netbanking", "Internet Banking Related Fraud"),
    ("wallet", "E-Wallet Related Fraud"),
])
def test_sub_category_follows_payment_method(method, expected):
    details = PAID.model_copy(update={"method": method})
    kit = build_kit(ReportRequest(analysis=COURIER, details=details))
    assert _field(kit, "Sub-category") == expected


def test_unknown_details_are_marked_for_the_user_to_fill():
    kit = build_kit(ReportRequest(analysis=COURIER, details=PaymentDetails(amount="5000", method="upi")))
    assert "[" in _field(kit, "Transaction ID / UTR")


# --- API -------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    get_settings.cache_clear()
    main.limiter.per_minute = 1000

    async def fake_extract(text):
        return PAID

    async def fake_transcribe(audio, extension, language):
        return "I sent 20000 by UPI from HDFC, UTR 412345678901", "gnani"

    monkeypatch.setattr(analyzer, "extract_payment", fake_extract)
    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    yield TestClient(main.app)
    get_settings.cache_clear()


def test_report_endpoint_builds_kit(client):
    body = {"analysis": COURIER.model_dump(), "message": "Pay now", "details": PAID.model_dump()}
    response = client.post("/api/report", json=body)
    assert response.status_code == 200
    kit = response.json()
    assert kit["lost_money"] is True
    assert kit["bank_email"]["href"].startswith("mailto:")
    assert kit["portal_url"].startswith("https://cybercrime.gov.in")


def test_report_endpoint_rejects_oversized_message(client):
    body = {"analysis": COURIER.model_dump(), "message": "a" * 7000}
    assert client.post("/api/report", json=body).status_code == 422


def test_details_endpoint_extracts_from_speech(client):
    response = client.post("/api/report/details", data={"language": "hi-IN"},
                           files={"audio": ("details.wav", b"RIFF", "audio/wav")})
    assert response.status_code == 200
    assert response.json()["details"]["transaction_id"] == "412345678901"
    assert "20000" in response.json()["transcript"]


def test_details_endpoint_needs_input(client):
    assert client.post("/api/report/details", data={"text": " "}).status_code == 422
