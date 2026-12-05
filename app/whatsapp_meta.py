"""WhatsApp bot on Meta's official WhatsApp Cloud API.

Same bot as the Vonage sandbox (app/whatsapp.py): this file only verifies Meta's webhook,
turns Meta's payload into the shared Inbound message, sends text replies and downloads media.
Both providers can run at once.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse

from app.config import MAX_TEXT_CHARS
from app.sms_feed import mask_number

log = logging.getLogger(__name__)
router = APIRouter()

GRAPH_BASE = "https://graph.facebook.com"
DEFAULT_GRAPH_VERSION = "v21.0"
MEDIA_HOST_SUFFIXES = (".fbsbx.com", ".facebook.com", ".whatsapp.net", ".fbcdn.net")
SIGNATURE_PREFIX = "sha256="


@dataclass(frozen=True)
class MetaSettings:
    access_token: str
    phone_number_id: str
    app_secret: str
    verify_token: str
    display_number: str
    graph_version: str

    @property
    def configured(self) -> bool:
        return bool(self.access_token and self.phone_number_id and self.app_secret)


def meta_settings() -> MetaSettings:
    return MetaSettings(
        access_token=os.getenv("META_ACCESS_TOKEN", "").strip(),
        phone_number_id=os.getenv("META_PHONE_NUMBER_ID", "").strip(),
        app_secret=os.getenv("META_APP_SECRET", "").strip(),
        verify_token=os.getenv("META_VERIFY_TOKEN", "").strip(),
        display_number=os.getenv("META_WHATSAPP_NUMBER", "").strip().lstrip("+").replace(" ", ""),
        graph_version=os.getenv("META_GRAPH_VERSION", DEFAULT_GRAPH_VERSION).strip(),
    )


def signature_valid(body: bytes, header: str, app_secret: str) -> bool:
    """Meta signs each webhook body with the app secret: X-Hub-Signature-256: sha256=<hex>."""
    if not app_secret or not header.startswith(SIGNATURE_PREFIX):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix(SIGNATURE_PREFIX))


def parse_messages(data: dict) -> list:
    """Turn a Meta webhook payload into shared Inbound messages. Delivery statuses are ignored."""
    from app.whatsapp import Inbound  # local import: app.whatsapp imports this module lazily

    messages = []
    for entry in data.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for raw in value.get("messages") or []:
                kind = str(raw.get("type", "text"))
                media = raw.get(kind) if isinstance(raw.get(kind), dict) else {}
                text = raw["text"].get("body", "") if kind == "text" and isinstance(raw.get("text"), dict) else str(media.get("caption", ""))
                messages.append(Inbound(
                    sender=str(raw.get("from", "")).lstrip("+"),
                    message_id=str(raw.get("id", "")),
                    kind=kind if kind in {"text", "image", "audio"} else "other",
                    text=text.strip()[:MAX_TEXT_CHARS],
                    media_url=str(media.get("id", "")),
                    provider="meta",
                ))
    return messages


async def send_text(to: str, body: str) -> None:
    from app.whatsapp import split_message

    settings = meta_settings()
    url = f"{GRAPH_BASE}/{settings.graph_version}/{settings.phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {settings.access_token}"}
    async with httpx.AsyncClient(timeout=20) as client:
        for part in split_message(body):
            response = await client.post(url, headers=headers, json={
                "messaging_product": "whatsapp", "to": to, "type": "text",
                "text": {"body": part, "preview_url": False},
            })
            if response.status_code >= 300:
                log.warning("Meta send to %s failed: %s %s", mask_number(to), response.status_code, response.text[:200])
                return


async def download_media(media_id: str, limit: int) -> tuple[bytes, str]:
    """Meta gives a media id; look up its short-lived URL, then fetch it with the same token."""
    settings = meta_settings()
    headers = {"Authorization": f"Bearer {settings.access_token}"}
    async with httpx.AsyncClient(timeout=30) as client:
        info = await client.get(f"{GRAPH_BASE}/{settings.graph_version}/{media_id}", headers=headers)
        info.raise_for_status()
        meta = info.json()
        url = str(meta.get("url", ""))
        host = urlparse(url).hostname or ""
        if urlparse(url).scheme != "https" or not host.endswith(MEDIA_HOST_SUFFIXES):
            raise ValueError(f"Unexpected media host: {host}")
        response = await client.get(url, headers=headers)
    response.raise_for_status()
    if len(response.content) > limit:
        raise ValueError("Media is too large.")
    content_type = str(meta.get("mime_type") or response.headers.get("content-type", ""))
    return response.content, content_type.split(";")[0].strip()


@router.get("/api/whatsapp/meta", include_in_schema=False)
async def verify_webhook(request: Request) -> PlainTextResponse:
    """Meta's one-time handshake when you save the webhook URL in the app dashboard."""
    settings = meta_settings()
    params = request.query_params
    token = params.get("hub.verify_token", "")
    if (params.get("hub.mode") == "subscribe" and settings.verify_token
            and hmac.compare_digest(token.encode(), settings.verify_token.encode())):
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification failed.")


@router.post("/api/whatsapp/meta", include_in_schema=False)
async def meta_webhook(request: Request, background: BackgroundTasks) -> Response:
    from app import whatsapp

    settings = meta_settings()
    if not settings.configured:
        raise HTTPException(status_code=503, detail="Meta WhatsApp is not configured.")
    body = await request.body()
    if not signature_valid(body, request.headers.get("x-hub-signature-256", ""), settings.app_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Expected JSON.") from exc
    for message in parse_messages(data if isinstance(data, dict) else {}):
        whatsapp.handle_inbound(message, background)
    return Response(status_code=200)
