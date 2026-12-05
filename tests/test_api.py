"""API and action-plan tests. Gemini and Gnani are mocked, so these run offline."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import analyzer, main, speech
from app.config import get_settings
from app.models import Analysis, Tactic
from app.playbooks import apply_strings, build_plan, narration, plan_strings
from app.sms_feed import mask_number

POLICE = Analysis(
    verdict="scam",
    scam_type="police_digital_arrest",
    claimed_identity="CBI officer",
    channel="video_call",
    asks_for=["money_transfer", "keep_secret"],
    tactics=[Tactic(name="secrecy", quote="Do not tell anyone", explanation="They want you alone.")],
    summary="Someone pretending to be CBI wants money.",
)
SAFE = POLICE.model_copy(update={"verdict": "likely_safe", "scam_type": "not_a_scam", "asks_for": [], "tactics": []})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SMS_WEBHOOK_TOKEN", "test-token")
    get_settings.cache_clear()
    main.limiter.per_minute = 1000
    main.feed._items.clear()

    async def fake_analyze(text, image=None):
        return SAFE if "hello" in text.lower() else POLICE

    async def fake_translate(strings, language):
        return [f"[{language}] {s}" if s else s for s in strings]

    async def fake_transcribe(audio, extension, language):
        return "you are under digital arrest", "gnani"

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)
    monkeypatch.setattr(analyzer, "translate", fake_translate)
    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    yield TestClient(main.app)
    get_settings.cache_clear()


def test_scam_plan_has_all_five_actions_in_order():
    plan = build_plan(POLICE)
    assert [s.key for s in plan.steps] == ["stop", "verify", "protect", "tell", "report"]
    assert "digital arrest" in plan.steps[1].body
    assert plan.steps[0].say_this
    assert any(b.href == "tel:1930" for b in plan.steps[-1].buttons)


def test_secrecy_request_is_called_out_in_stop_step():
    assert "keep it secret" in build_plan(POLICE).steps[0].body


def test_safe_message_has_no_report_step_and_never_says_fully_safe():
    plan = build_plan(SAFE)
    assert "report" not in [s.key for s in plan.steps]
    assert "stay alert" in plan.headline


def test_family_plan_offers_whatsapp_check_with_real_person():
    plan = build_plan(POLICE.model_copy(update={"scam_type": "family_impersonation"}))
    verify = plan.steps[1]
    assert verify.buttons[0].kind == "whatsapp"
    assert verify.buttons[0].href.startswith("https://wa.me/?text=")


def test_translation_round_trip_keeps_structure():
    plan = build_plan(POLICE)
    strings = plan_strings(plan)
    translated = apply_strings(plan, [s.upper() for s in strings])
    assert translated.headline == plan.headline.upper()
    assert len(translated.steps) == len(plan.steps)
    assert translated.steps[0].buttons == plan.steps[0].buttons
    assert translated.already_did[0].steps[0] == plan.already_did[0].steps[0].upper()
    assert len(narration(translated)) <= 1800


def test_mask_number_hides_middle_digits():
    assert mask_number("+91 98765 43210") == "9198XXXX10"
    assert mask_number("VK-SBI") == "VK-SBI"


def test_check_text_returns_plan(client):
    response = client.post("/api/check", data={"text": "CBI calling", "language": "en-IN"})
    assert response.status_code == 200
    body = response.json()
    assert body["analysis"]["verdict"] == "scam"
    assert body["plan"]["steps"][0]["key"] == "stop"
    assert body["narration"]


def test_check_translates_plan(client):
    body = client.post("/api/check", data={"text": "CBI calling", "language": "hi-IN"}).json()
    assert body["plan"]["headline"].startswith("[hi-IN]")


def test_unknown_language_falls_back_to_english(client):
    body = client.post("/api/check", data={"text": "CBI calling", "language": "xx"}).json()
    assert body["language"] == "en-IN"


def test_check_requires_some_input(client):
    assert client.post("/api/check", data={"text": "  "}).status_code == 422


def test_check_rejects_too_long_text(client):
    assert client.post("/api/check", data={"text": "a" * 7000}).status_code == 413


def test_check_rejects_unsupported_audio(client):
    response = client.post("/api/check", files={"audio": ("call.exe", b"x", "application/octet-stream")})
    assert response.status_code == 415


def test_check_rejects_unsupported_image(client):
    response = client.post("/api/check", files={"image": ("a.gif", b"GIF89a", "image/gif")})
    assert response.status_code == 415


def test_check_audio_uses_transcript(client):
    response = client.post("/api/check", files={"audio": ("call.wav", b"RIFF", "audio/wav")})
    body = response.json()
    assert body["transcript"] == "you are under digital arrest"
    assert body["speech_provider"] == "gnani"


def test_sms_webhook_requires_token(client):
    response = client.post("/api/sms", json={"from": "9876543210", "text": "KYC expired"})
    assert response.status_code == 401
    response = client.post("/api/sms?token=wrong", json={"from": "9876543210", "text": "KYC expired"})
    assert response.status_code == 401


def test_sms_webhook_adds_masked_item_to_feed(client):
    response = client.post("/api/sms?token=test-token", json={"from": "9876543210", "text": "KYC expired"})
    assert response.status_code == 200
    items = client.get("/api/sms/feed").json()["items"]
    assert items[0]["sender"] == "9876XXXX10"
    assert items[0]["result"]["analysis"]["verdict"] == "scam"


def test_sms_webhook_accepts_token_header(client):
    response = client.post("/api/sms", headers={"x-webhook-token": "test-token"}, json={"from": "1", "text": "hi"})
    assert response.status_code == 200


def test_demo_sms_and_feed_since_filter(client):
    client.post("/api/sms/demo", json={"sender": "VK-TEST", "text": "hello there"})
    items = client.get("/api/sms/feed").json()["items"]
    assert items[0]["source"] == "demo"
    later = client.get(f"/api/sms/feed?since={items[0]['received_at']}").json()["items"]
    assert later == []


def test_rate_limit_returns_429(client):
    main.limiter.per_minute = 1
    main.limiter._hits.clear()
    assert client.post("/api/check", data={"text": "CBI"}).status_code == 200
    assert client.post("/api/check", data={"text": "CBI"}).status_code == 429


def test_pages_and_health(client):
    for path in ("/", "/check"):
        assert client.get(path).status_code == 200
    assert client.get("/live").status_code == 404
    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert client.get("/").headers["x-frame-options"] == "DENY"


# --- Link inspection -------------------------------------------------------

from app.links import inspect, inspect_all, registrable_domain  # noqa: E402


def test_lookalike_bank_domain_is_danger():
    check = inspect("http://sbi-kyc-update.top/verify")
    assert check.risk == "danger"
    assert any("official" in r for r in check.reasons)


def test_official_bank_domain_is_ok():
    assert inspect("https://www.onlinesbi.sbi.co.in/").risk == "ok" or inspect("https://sbi.co.in").risk == "ok"
    assert inspect("https://www.hdfcbank.com/personal").risk == "ok"


def test_shortener_and_ip_links_are_flagged():
    assert inspect("https://bit.ly/3abc").risk == "caution"
    assert inspect("http://192.168.4.20/login").risk == "danger"


def test_registrable_domain_handles_indian_suffixes():
    assert registrable_domain("www.onlinesbi.sbi.co.in") == "sbi.co.in"
    assert registrable_domain("pay.indiapost.gov.in") == "indiapost.gov.in"


def test_links_found_in_plain_text_without_scheme():
    found = inspect_all("Update now: sbi-kyc-verify.top/update or call us")
    assert found and found[0].domain == "sbi-kyc-verify.top"


def test_dangerous_link_escalates_safe_verdict(client):
    body = client.post("/api/check", data={"text": "hello visit http://hdfc-rewards.xyz/claim"}).json()
    assert body["analysis"]["verdict"] == "suspicious"
    assert body["links"][0]["risk"] == "danger"


def test_whatsapp_messages_are_translated(client):
    body = client.post("/api/check", data={"text": "CBI calling", "language": "hi-IN"}).json()
    hrefs = [b["href"] for s in body["plan"]["steps"] for b in s["buttons"] if b["kind"] == "whatsapp"]
    assert hrefs and all("%5Bhi-IN%5D" in h for h in hrefs)


def test_english_whatsapp_messages_unchanged(client):
    body = client.post("/api/check", data={"text": "CBI calling", "language": "en-IN"}).json()
    hrefs = [b["href"] for s in body["plan"]["steps"] for b in s["buttons"] if b["kind"] == "whatsapp"]
    assert hrefs and all("%5B" not in h for h in hrefs)
