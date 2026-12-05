"""WhatsApp bot over the Vonage Messages API Sandbox.

Vonage POSTs every incoming WhatsApp message to /api/whatsapp as JSON. We answer 200 at once
(Vonage retries anything slower or non-2xx), then run the normal check in the background and
reply through the Messages API. Anyone can join the sandbox by sending its passphrase.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import Response

from app import speech
from app.config import ALLOWED_IMAGE_TYPES, MAX_AUDIO_BYTES, MAX_IMAGE_BYTES, MAX_TEXT_CHARS, SUPPORTED_LANGUAGES
from app.models import CheckResult
from app.ratelimit import RateLimiter
from app.sms_feed import feed, mask_number

log = logging.getLogger("holdon.whatsapp")
router = APIRouter()

SANDBOX_URL = "https://messages-sandbox.nexmo.com/v1/messages"
SANDBOX_NUMBER = "14157386102"
MAX_REPLY_CHARS = 3500  # WhatsApp allows 4096; one bubble saves the sandbox's 100 messages/month
MESSAGES_PER_MINUTE = 10
SEEN_IDS = 500
AUDIO_TYPES = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/aac": "aac", "audio/wav": "wav"}
AUDIO_EXTENSIONS = set(AUDIO_TYPES.values())
MEDIA_HOST_SUFFIXES = (".nexmo.com", ".vonage.com", ".whatsapp.net", ".fbcdn.net", ".amazonaws.com")
GREETINGS = {"hi", "hii", "hello", "hey", "help", "start", "menu", "namaste"}
ALREADY_DID = {"already", "already did", "help now", "i paid", "already paid", "i shared otp", "shared otp", "installed app"}
LANGUAGE_NAMES = {name.lower(): code for code, name in SUPPORTED_LANGUAGES.items()}
VERDICT_LABEL = {"scam": "🚨 *SCAM*", "suspicious": "⚠️ *SUSPICIOUS*", "likely_safe": "✅ *Looks normal*"}

WELCOME = (
    "👋 *Hold On* checks if a message or call is a scam, before you lose money.\n\n"
    "Send me any of these:\n"
    "• the message you got (paste or forward it)\n"
    "• a 🎤 voice note of what the caller said\n"
    "• a 📷 screenshot\n\n"
    "Reply in your language: send *hindi*, *kannada*, *tamil*, *telugu*... "
    "If you already paid or shared an OTP, send *already paid*."
)
CHECKING = "⏳ Hold on, checking this for you. Do not pay or share any OTP meanwhile."
PROTECT_PROMPT = "Already paid, shared an OTP or installed an app? Send *already paid* for exact steps."
FAILED = "We could not check this right now. If someone is asking for money or an OTP, do not send it. Call 1930 for help."


@dataclass(frozen=True)
class VonageSettings:
    api_key: str
    api_secret: str
    signature_secret: str
    webhook_token: str
    number: str
    passphrase: str
    messages_url: str


def vonage_settings() -> VonageSettings:
    return VonageSettings(
        # Strip: a secret pasted into a dashboard with a trailing space fails Vonage auth with 401.
        api_key=os.getenv("VONAGE_API_KEY", "").strip(),
        api_secret=os.getenv("VONAGE_API_SECRET", "").strip(),
        signature_secret=os.getenv("VONAGE_SIGNATURE_SECRET", "").strip(),
        webhook_token=os.getenv("WHATSAPP_WEBHOOK_TOKEN", "").strip(),
        number=os.getenv("VONAGE_WHATSAPP_NUMBER", SANDBOX_NUMBER).strip().lstrip("+"),
        passphrase=os.getenv("VONAGE_SANDBOX_PASSPHRASE", "").strip(),
        messages_url=os.getenv("VONAGE_MESSAGES_URL", SANDBOX_URL).strip(),
    )


class SenderState:
    """Per-sender language choice and last result, plus recently seen message ids. Memory only."""

    def __init__(self) -> None:
        self._language: dict[str, str] = {}
        self._last: dict[str, CheckResult] = {}
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._lock = threading.Lock()

    def language(self, sender: str) -> str:
        with self._lock:
            return self._language.get(sender, "en-IN")

    def set_language(self, sender: str, code: str) -> None:
        with self._lock:
            self._language[sender] = code

    def last(self, sender: str) -> CheckResult | None:
        with self._lock:
            return self._last.get(sender)

    def remember(self, sender: str, result: CheckResult) -> None:
        with self._lock:
            self._last[sender] = result

    def first_time(self, message_id: str) -> bool:
        """False if Vonage already delivered this message (it retries on slow answers)."""
        if not message_id:
            return True
        with self._lock:
            if message_id in self._seen:
                return False
            self._seen[message_id] = None
            if len(self._seen) > SEEN_IDS:
                self._seen.popitem(last=False)
            return True

    def clear(self) -> None:
        with self._lock:
            self._language.clear()
            self._last.clear()
            self._seen.clear()


state = SenderState()
limiter = RateLimiter(MESSAGES_PER_MINUTE)


# ---------- Webhook authentication ----------

def _b64url_decode(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def verify_vonage_jwt(token: str, secret: str, body: bytes) -> bool:
    """Vonage signs webhooks with an HS256 JWT; payload_hash is SHA-256 of the raw body."""
    try:
        header_b64, claims_b64, signature_b64 = token.split(".")
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(claims_b64))
    except (ValueError, json.JSONDecodeError):
        return False
    if header.get("alg") != "HS256":
        return False
    expected = hmac.new(secret.encode(), f"{header_b64}.{claims_b64}".encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64url_decode(signature_b64)):
        return False
    if "exp" in claims and float(claims["exp"]) < time.time():
        return False
    payload_hash = claims.get("payload_hash")
    return not payload_hash or hmac.compare_digest(payload_hash, hashlib.sha256(body).hexdigest())


def is_authentic(request: Request, body: bytes, settings: VonageSettings) -> bool:
    token = request.query_params.get("token", "")
    if settings.webhook_token and hmac.compare_digest(token.encode(), settings.webhook_token.encode()):
        return True
    auth = request.headers.get("authorization", "")
    if settings.signature_secret and auth.startswith("Bearer "):
        return verify_vonage_jwt(auth.removeprefix("Bearer ").strip(), settings.signature_secret, body)
    return False


# ---------- Vonage plumbing ----------

async def send_whatsapp(to: str, body: str) -> None:
    settings = vonage_settings()
    async with httpx.AsyncClient(timeout=20, auth=(settings.api_key, settings.api_secret)) as client:
        for part in split_message(body):
            response = await client.post(
                settings.messages_url,
                json={"from": settings.number, "to": to, "channel": "whatsapp", "message_type": "text", "text": part},
                headers={"Accept": "application/json"},
            )
            if response.status_code >= 300:
                log.warning("Vonage send to %s failed: %s %s", mask_number(to), response.status_code, response.text[:200])
                return


async def download_media(url: str, limit: int) -> tuple[bytes, str]:
    """Return (bytes, content type). Vonage media URLs work without credentials for 48 hours."""
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme != "https" or not host.endswith(MEDIA_HOST_SUFFIXES):
        raise ValueError(f"Unexpected media host: {host}")
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        response = await client.get(url)
    response.raise_for_status()
    if len(response.content) > limit:
        raise ValueError("Media is too large.")
    return response.content, response.headers.get("content-type", "").split(";")[0].strip()


# ---------- Message text ----------

def split_message(text: str, limit: int = MAX_REPLY_CHARS) -> list[str]:
    """Split on blank lines so each WhatsApp bubble stays under the limit."""
    parts: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        current = block[:limit]
    if current:
        parts.append(current)
    return parts


def _buttons_text(step) -> list[str]:
    lines = []
    for button in step.buttons:
        if button.kind == "call":
            number = button.href.removeprefix("tel:")
            lines.append(f"📞 {button.label}" if number in button.label else f"📞 {button.label}: {number}")
        elif button.kind == "link":
            lines.append(f"🔗 {button.label}: {button.href}")
    return lines


def format_result(result: CheckResult) -> str:
    analysis, plan = result.analysis, result.plan
    head = [f"{VERDICT_LABEL[analysis.verdict]}\n*{plan.headline}*"]
    if analysis.claimed_identity and analysis.verdict != "likely_safe":
        head.append(f"They are pretending to be: *{analysis.claimed_identity}*")
    tricks = [f'• {t.explanation} ("{t.quote}")' for t in analysis.tactics[:3]]
    if tricks:
        head.append("Tricks they used:\n" + "\n".join(tricks))
    blocks = ["\n\n".join(head)]
    for number, step in enumerate(plan.steps, start=1):
        # The web page's protect step points at tappable options; on WhatsApp the user sends a command instead.
        body = PROTECT_PROMPT if step.key == "protect" else step.body
        lines = [f"*{number}. {step.title}*", body]
        if step.say_this:
            lines.append(f'Say: _"{step.say_this}"_')
        lines.extend(_buttons_text(step))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def format_already_did(result: CheckResult) -> str:
    blocks = ["*Act fast. Every minute counts.*"]
    for fix in result.plan.already_did:
        blocks.append(f"*{fix.label}*\n" + "\n".join(f"• {step}" for step in fix.steps))
    return "\n\n".join(blocks)


def parse_language(text: str) -> str | None:
    words = text.lower().replace("language", " ").replace("lang", " ").split()
    if len(words) != 1:
        return None
    return LANGUAGE_NAMES.get(words[0])


# ---------- Inbound messages ----------

@dataclass(frozen=True)
class Inbound:
    sender: str
    message_id: str
    kind: str  # text, image, audio, other
    text: str
    media_url: str  # Vonage: a download URL. Meta: a media id.
    provider: str = "vonage"  # vonage or meta


async def reply(message: Inbound, body: str) -> None:
    """Answer on the same provider the message came in on."""
    if message.provider == "meta":
        from app import whatsapp_meta

        await whatsapp_meta.send_text(message.sender, body)
    else:
        await send_whatsapp(message.sender, body)


async def fetch_media(message: Inbound, limit: int) -> tuple[bytes, str]:
    if message.provider == "meta":
        from app import whatsapp_meta

        return await whatsapp_meta.download_media(message.media_url, limit)
    return await download_media(message.media_url, limit)


def handle_inbound(message: Inbound, background: BackgroundTasks) -> None:
    """Shared by both providers: drop duplicates, rate limit, then answer a command or run a check."""
    if not message.sender or not state.first_time(message.message_id):
        return
    if not limiter.allow(message.sender):
        return
    quick = quick_reply(message)
    if quick:
        background.add_task(reply, message, quick)
    else:
        background.add_task(process_message, message)


def parse_inbound(data: dict) -> Inbound:
    kind = str(data.get("message_type", "text"))
    media = data.get(kind) if isinstance(data.get(kind), dict) else {}
    text = data.get("text") if isinstance(data.get("text"), str) else ""
    return Inbound(
        sender=str(data.get("from", "")).lstrip("+"),
        message_id=str(data.get("message_uuid", "")),
        kind=kind if kind in {"text", "image", "audio"} else "other",
        text=(text or str(media.get("caption", ""))).strip()[:MAX_TEXT_CHARS],
        media_url=str(media.get("url", "")),
    )


async def _media_input(message: Inbound, language: str) -> tuple[str, tuple[bytes, str] | None, str]:
    """Return (text from voice note, image, error message)."""
    if message.kind == "other" or not message.media_url:
        return "", None, "I can read text, voice notes and screenshots (PNG, JPG). Please send one of those."
    limit = MAX_IMAGE_BYTES if message.kind == "image" else MAX_AUDIO_BYTES
    data, content_type = await fetch_media(message, limit)
    if message.kind == "image":
        mime = content_type if content_type in ALLOWED_IMAGE_TYPES else "image/jpeg"
        return "", (data, mime), ""
    extension = AUDIO_TYPES.get(content_type) or message.media_url.rsplit(".", 1)[-1].lower()
    transcript, _provider = await speech.transcribe(data, extension if extension in AUDIO_EXTENSIONS else "ogg", language)
    return transcript, None, "" if transcript else "I could not hear that voice note. Please type what they said."


async def process_message(message: Inbound) -> None:
    from app.main import run_check  # local import: app.main includes this router

    language = state.language(message.sender)
    if message.provider == "meta":  # the Vonage sandbox has 100 messages a month, so it gets one reply per check
        await reply(message, CHECKING)
    try:
        image, voice = None, ""
        if message.kind != "text":
            voice, image, error = await _media_input(message, language)
            if error:
                await reply(message, error)
                return
        combined = f"{message.text}\n{voice}".strip()
        result = await run_check(combined, language, image, voice, "gnani" if voice else "")
    except HTTPException:
        await reply(message, FAILED)
        return
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("WhatsApp media from %s failed: %s", mask_number(message.sender), exc)
        await reply(message, "I could not open that file. Please send it again, or type the message.")
        return
    state.remember(message.sender, result)
    feed.add(message.sender, combined or "[screenshot]", result, source="whatsapp")
    await reply(message, format_result(result))


def quick_reply(message: Inbound) -> str | None:
    """Commands answered without a check."""
    if message.kind != "text":
        return None
    lowered = message.text.lower().strip(" .!?")
    if not lowered or lowered in GREETINGS or lowered.startswith("join "):
        return WELCOME
    code = parse_language(lowered)
    if code:
        state.set_language(message.sender, code)
        return f"✅ I will reply in {SUPPORTED_LANGUAGES[code]}. Now send me the message, voice note or screenshot."
    if lowered in ALREADY_DID:
        last = state.last(message.sender)
        return format_already_did(last) if last else "Send me the scam message first, then *already paid* for recovery steps. Call 1930 now if you lost money."
    return None


@router.post("/api/whatsapp", include_in_schema=False)
async def whatsapp_webhook(request: Request, background: BackgroundTasks) -> Response:
    settings = vonage_settings()
    if not settings.api_key or not (settings.webhook_token or settings.signature_secret):
        raise HTTPException(status_code=503, detail="WhatsApp is not configured.")
    body = await request.body()
    if not is_authentic(request, body, settings):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Expected JSON.") from exc
    if not isinstance(data, dict) or data.get("channel") != "whatsapp":
        return Response(status_code=200)
    log.info("WhatsApp inbound fields: %s", sorted(data.keys()))
    handle_inbound(parse_inbound(data), background)
    return Response(status_code=200)


@router.post("/api/whatsapp/status", include_in_schema=False)
async def whatsapp_status() -> Response:
    """Delivery receipts. Accepted so Vonage does not retry; nothing is stored."""
    return Response(status_code=200)


@router.get("/api/whatsapp/link")
async def whatsapp_link() -> dict:
    """The wa.me link for the "Check on WhatsApp" buttons: Meta's number if set up, else the Vonage sandbox."""
    from app.whatsapp_meta import meta_settings

    meta = meta_settings()
    if meta.configured and meta.display_number:
        return {"available": True, "url": f"https://wa.me/{meta.display_number}?text=Hi", "number": meta.display_number, "join_message": ""}
    settings = vonage_settings()
    if not settings.passphrase:
        return {"available": False, "url": "", "number": settings.number, "join_message": ""}
    return {
        "available": True,
        "url": f"https://wa.me/{settings.number}?text={quote(settings.passphrase)}",
        "number": settings.number,
        "join_message": settings.passphrase,
    }
