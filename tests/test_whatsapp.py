"""WhatsApp (Vonage sandbox) bot tests. Gemini, Gnani and Vonage are mocked, so these run offline."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import analyzer, main, speech, whatsapp
from app.models import Analysis, CheckResult, Tactic
from app.playbooks import build_plan
from app.whatsapp import format_result, split_message, verify_vonage_jwt

SECRET = "signature-secret"
SENDER = "919876543210"

POLICE = Analysis(
    verdict="scam",
    scam_type="police_digital_arrest",
    claimed_identity="CBI officer",
    channel="call",
    asks_for=["money_transfer"],
    tactics=[Tactic(name="secrecy", quote="Do not tell anyone", explanation="They want you alone.")],
    summary="Someone pretending to be CBI wants money.",
)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(body: bytes, secret: str = SECRET, **claims) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = {"api_key": "1839f276", "iat": int(time.time()), "payload_hash": hashlib.sha256(body).hexdigest(), **claims}
    body_part = _b64(json.dumps(payload).encode())
    signature = hmac.new(secret.encode(), f"{header}.{body_part}".encode(), hashlib.sha256).digest()
    return f"{header}.{body_part}.{_b64(signature)}"


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("VONAGE_API_KEY", "1839f276")
    monkeypatch.setenv("VONAGE_API_SECRET", "api-secret")
    monkeypatch.setenv("VONAGE_SIGNATURE_SECRET", SECRET)
    monkeypatch.setenv("VONAGE_SANDBOX_PASSPHRASE", "Join test words")
    monkeypatch.delenv("WHATSAPP_WEBHOOK_TOKEN", raising=False)
    whatsapp.state.clear()
    whatsapp.limiter.per_minute = 1000
    main.limiter.per_minute = 1000
    main.feed._items.clear()
    sent: list[tuple[str, str]] = []
    seen: dict = {}

    async def fake_analyze(text, image=None):
        seen["text"], seen["image"] = text, image
        return POLICE

    async def fake_translate(strings, language):
        return [f"[{language}] {s}" if s else s for s in strings]

    async def fake_transcribe(audio, extension, language):
        seen["audio_extension"] = extension
        return "you are under digital arrest", "gnani"

    async def fake_send(to, body):
        sent.append((to, body))

    async def fake_download(url, limit):
        return b"media-bytes", "audio/ogg" if "audio" in url else "image/jpeg"

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)
    monkeypatch.setattr(analyzer, "translate", fake_translate)
    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    monkeypatch.setattr(whatsapp, "send_whatsapp", fake_send)
    monkeypatch.setattr(whatsapp, "download_media", fake_download)
    client = TestClient(main.app)
    client.sent, client.seen = sent, seen
    return client


_counter = iter(range(10_000))


def post(client, fields: dict, token: str | None = None):
    payload = {"channel": "whatsapp", "from": SENDER, "to": "14157386102",
               "message_uuid": f"uuid-{next(_counter)}", "message_type": "text", **fields}
    body = json.dumps(payload).encode()
    auth = token if token is not None else make_jwt(body)
    return client.post("/api/whatsapp", content=body,
                       headers={"Content-Type": "application/json", "Authorization": f"Bearer {auth}"})


def replies(client) -> list[str]:
    return [body for _, body in client.sent]


def test_rejects_unsigned_or_forged_webhook(bot):
    assert post(bot, {"text": "pay now"}, token="forged.token.value").status_code == 401
    assert post(bot, {"text": "pay now"}, token=make_jwt(b"other", secret="wrong")).status_code == 401
    assert bot.sent == []


def test_rejects_body_that_does_not_match_signed_hash(bot):
    signed_for_other_body = make_jwt(b'{"text": "something else"}')
    assert post(bot, {"text": "pay now"}, token=signed_for_other_body).status_code == 401


def test_url_token_is_accepted_when_configured(bot, monkeypatch):
    monkeypatch.setenv("WHATSAPP_WEBHOOK_TOKEN", "url-secret")
    body = json.dumps({"channel": "whatsapp", "from": SENDER, "message_type": "text", "text": "hi"})
    response = bot.post("/api/whatsapp?token=url-secret", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 200
    assert "Hold On" in replies(bot)[-1]


def test_not_configured_returns_503(bot, monkeypatch):
    monkeypatch.delenv("VONAGE_SIGNATURE_SECRET")
    assert post(bot, {"text": "hi"}).status_code == 503


def test_greeting_and_join_message_get_welcome(bot):
    post(bot, {"text": "Hi"})
    post(bot, {"text": "Join test words"})
    assert all("Hold On" in r for r in replies(bot))
    assert bot.seen == {}


def test_scam_text_is_acknowledged_then_answered_with_plan(bot):
    assert post(bot, {"text": "CBI officer: you are under digital arrest, pay 50000"}).status_code == 200
    (answer,) = replies(bot)  # one reply per check: the sandbox has 100 messages a month
    assert "SCAM" in answer and "CBI officer" in answer
    assert "*1." in answer and "*5." in answer and "1930" in answer
    assert bot.sent[-1][0] == SENDER


def test_duplicate_delivery_is_processed_once(bot):
    payload = {"channel": "whatsapp", "from": SENDER, "message_uuid": "same-id", "message_type": "text", "text": "pay the fine"}
    body = json.dumps(payload).encode()
    for _ in range(2):
        bot.post("/api/whatsapp", content=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {make_jwt(body)}"})
    assert len(replies(bot)) == 1  # one answer, not two


def test_check_shows_on_live_feed_with_masked_number(bot):
    post(bot, {"text": "pay the fine now"})
    item = main.feed.list()[0]
    assert item["source"] == "whatsapp"
    assert "9876543210" not in item["sender"]


def test_language_command_switches_reply_language(bot):
    post(bot, {"text": "hindi"})
    assert "Hindi" in replies(bot)[-1]
    post(bot, {"text": "pay the fine now"})
    assert "[hi-IN]" in replies(bot)[-1]


def test_voice_note_is_transcribed_and_checked(bot):
    post(bot, {"message_type": "audio", "audio": {"url": "https://api-us.nexmo.com/v3/media/audio-1"}})
    assert bot.seen["audio_extension"] == "ogg"
    assert "digital arrest" in bot.seen["text"]
    assert "SCAM" in replies(bot)[-1]


def test_screenshot_is_sent_to_analyzer_as_image(bot):
    post(bot, {"message_type": "image", "image": {"url": "https://api-us.nexmo.com/v3/media/img-1", "caption": "is this real?"}})
    assert bot.seen["image"] == (b"media-bytes", "image/jpeg")
    assert "is this real?" in bot.seen["text"]


def test_unsupported_media_gets_a_clear_message(bot):
    post(bot, {"message_type": "file", "file": {"url": "https://api-us.nexmo.com/v3/media/doc"}})
    assert "voice notes and screenshots" in replies(bot)[-1]


def test_already_paid_after_a_check_sends_recovery_steps(bot):
    post(bot, {"text": "pay the fine now"})
    post(bot, {"text": "already paid"})
    assert "Act fast" in replies(bot)[-1]


def test_non_whatsapp_and_status_callbacks_are_ignored(bot):
    assert post(bot, {"channel": "sms", "text": "hi"}).status_code == 200
    assert bot.post("/api/whatsapp/status", json={"status": "delivered"}).status_code == 200
    assert bot.sent == []


def test_join_link_prefills_the_sandbox_passphrase(bot):
    data = bot.get("/api/whatsapp/link").json()
    assert data["available"] is True
    assert data["url"] == "https://wa.me/14157386102?text=Join%20test%20words"


def test_media_download_refuses_unexpected_hosts():
    import asyncio
    with pytest.raises(ValueError):
        asyncio.run(whatsapp.download_media("https://evil.example.com/x.ogg", 100))


def test_expired_jwt_is_rejected():
    body = b"{}"
    assert verify_vonage_jwt(make_jwt(body), SECRET, body)
    assert not verify_vonage_jwt(make_jwt(body, exp=time.time() - 10), SECRET, body)


def test_split_message_keeps_every_part_under_limit():
    text = "\n\n".join("x" * 400 for _ in range(10))
    parts = split_message(text, limit=1000)
    assert len(parts) > 1
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(parts).count("x") == 4000


def test_full_scam_reply_fits_in_one_whatsapp_message():
    text = format_result(CheckResult(analysis=POLICE, plan=build_plan(POLICE), language="en-IN"))
    assert len(split_message(text)) == 1
    assert "Send *already paid*" in text and "Tap" not in text


def test_safe_reply_does_not_name_an_impersonator():
    safe = POLICE.model_copy(update={"verdict": "likely_safe", "scam_type": "not_a_scam", "tactics": []})
    text = format_result(CheckResult(analysis=safe, plan=build_plan(safe), language="en-IN"))
    assert "Looks normal" in text and "pretending to be" not in text
