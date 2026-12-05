"""WhatsApp bot on Meta's Cloud API. Gemini, Gnani and Meta's Graph API are mocked."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import analyzer, main, speech, whatsapp, whatsapp_meta
from app.models import Analysis, Tactic

APP_SECRET = "meta-app-secret"
SENDER = "919876543210"

POLICE = Analysis(
    verdict="scam", scam_type="police_digital_arrest", claimed_identity="CBI officer", channel="call",
    asks_for=["money_transfer"], summary="Someone pretending to be CBI wants money.",
    tactics=[Tactic(name="secrecy", quote="Do not tell anyone", explanation="They want you alone.")],
)


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", "test-access-token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "111222333")
    monkeypatch.setenv("META_APP_SECRET", APP_SECRET)
    monkeypatch.setenv("META_VERIFY_TOKEN", "my-verify-phrase")
    monkeypatch.setenv("META_WHATSAPP_NUMBER", "+1 555 000 1111")
    whatsapp.state.clear()
    whatsapp.limiter.per_minute = 1000
    main.limiter.per_minute = 1000
    sent: list[tuple[str, str]] = []
    seen: dict = {}

    async def fake_analyze(text, image=None):
        seen["text"], seen["image"] = text, image
        return POLICE

    async def fake_translate(strings, language):
        return strings

    async def fake_transcribe(audio, extension, language):
        seen["audio_extension"] = extension
        return "you are under digital arrest", "gnani"

    async def fake_send(to, body):
        sent.append((to, body))

    async def fake_download(media_id, limit):
        seen["media_id"] = media_id
        return b"media-bytes", "audio/ogg" if media_id.startswith("audio") else "image/jpeg"

    async def vonage_must_not_send(to, body):
        raise AssertionError("Meta messages must be answered on Meta")

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)
    monkeypatch.setattr(analyzer, "translate", fake_translate)
    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    monkeypatch.setattr(whatsapp_meta, "send_text", fake_send)
    monkeypatch.setattr(whatsapp_meta, "download_media", fake_download)
    monkeypatch.setattr(whatsapp, "send_whatsapp", vonage_must_not_send)
    client = TestClient(main.app)
    client.sent, client.seen = sent, seen
    return client


_ids = iter(range(10_000))


def payload(message: dict) -> dict:
    message = {"from": SENDER, "id": f"wamid.{next(_ids)}", "timestamp": "1764900000", **message}
    return {"object": "whatsapp_business_account", "entry": [{"id": "waba", "changes": [{
        "field": "messages",
        "value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "111222333"}, "messages": [message]},
    }]}]}


def post(client, data: dict, secret: str = APP_SECRET):
    body = json.dumps(data).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/whatsapp/meta", content=body,
                       headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature})


def test_webhook_handshake_returns_challenge_only_for_right_token(bot):
    ok = bot.get("/api/whatsapp/meta", params={"hub.mode": "subscribe", "hub.verify_token": "my-verify-phrase", "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = bot.get("/api/whatsapp/meta", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_rejects_unsigned_or_wrongly_signed_webhook(bot):
    assert post(bot, payload({"type": "text", "text": {"body": "pay now"}}), secret="wrong").status_code == 401
    response = bot.post("/api/whatsapp/meta", json=payload({"type": "text", "text": {"body": "pay now"}}))
    assert response.status_code == 401
    assert bot.sent == []


def test_not_configured_returns_503(bot, monkeypatch):
    monkeypatch.delenv("META_ACCESS_TOKEN")
    assert post(bot, payload({"type": "text", "text": {"body": "hi"}})).status_code == 503


def test_scam_text_gets_ack_then_plan_on_meta(bot):
    assert post(bot, payload({"type": "text", "text": {"body": "CBI: you are under digital arrest, pay 50000"}})).status_code == 200
    ack, answer = [body for _, body in bot.sent]
    assert "checking this for you" in ack
    assert "SCAM" in answer and "CBI officer" in answer and "1930" in answer
    assert all(to == SENDER for to, _ in bot.sent)


def test_greeting_gets_welcome_without_a_check(bot):
    post(bot, payload({"type": "text", "text": {"body": "Hi"}}))
    assert "Hold On" in bot.sent[-1][1]
    assert bot.seen == {}


def test_voice_note_is_downloaded_by_media_id_and_transcribed(bot):
    post(bot, payload({"type": "audio", "audio": {"id": "audio-123", "mime_type": "audio/ogg; codecs=opus", "voice": True}}))
    assert bot.seen["media_id"] == "audio-123"
    assert bot.seen["audio_extension"] == "ogg"
    assert "digital arrest" in bot.seen["text"]


def test_screenshot_caption_and_image_are_checked(bot):
    post(bot, payload({"type": "image", "image": {"id": "image-9", "mime_type": "image/jpeg", "caption": "is this real?"}}))
    assert bot.seen["image"] == (b"media-bytes", "image/jpeg")
    assert "is this real?" in bot.seen["text"]


def test_status_updates_are_ignored(bot):
    data = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {"statuses": [{"status": "read"}]}}]}]}
    assert post(bot, data).status_code == 200
    assert bot.sent == []


def test_duplicate_delivery_is_processed_once(bot):
    data = payload({"type": "text", "text": {"body": "pay the fine"}})
    post(bot, data)
    post(bot, data)
    assert len(bot.sent) == 2  # ack + answer once


def test_link_points_to_meta_number_when_configured(bot):
    link = bot.get("/api/whatsapp/link").json()
    assert link["available"] is True
    assert link["url"] == "https://wa.me/15550001111?text=Hi"


def test_signature_helper():
    body = b'{"a":1}'
    good = "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()
    assert whatsapp_meta.signature_valid(body, good, "s")
    assert not whatsapp_meta.signature_valid(body, good, "other")
    assert not whatsapp_meta.signature_valid(body, "md5=abc", "s")
    assert not whatsapp_meta.signature_valid(body, good, "")
