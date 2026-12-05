"""HTTP API and pages for Hold On."""

from __future__ import annotations

import asyncio
import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import analyzer, speech
from app.config import (
    ALLOWED_AUDIO_EXTENSIONS,
    ALLOWED_IMAGE_TYPES,
    MAX_AUDIO_BYTES,
    MAX_IMAGE_BYTES,
    MAX_TEXT_CHARS,
    SUPPORTED_LANGUAGES,
    get_settings,
)
from app.links import LinkCheck, inspect_all
from app.models import Analysis, CheckResult
from app.playbooks import WHATSAPP_TEXTS, apply_strings, build_plan, localize_whatsapp, narration, plan_strings
from app.ratelimit import RateLimiter
from app.report import PaymentDetails, ReportKit, ReportRequest, build_kit
from app.sms_feed import feed
from app.whatsapp import router as whatsapp_router
from app.whatsapp_meta import router as whatsapp_meta_router

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("holdon")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
PAGES = {"/": "index.html", "/check": "check.html"}

async def translate_plan_strings(strings: list[str], damage_count: int, language: str) -> tuple[list[str], list[str]]:
    """Translate the scam-specific part, the shared 'already did' part and the WhatsApp messages in parallel.

    The shared parts are identical for every scam type, so after the first request they are cache hits.
    Returns (plan strings, WhatsApp messages).
    """
    head, tail = strings[:-damage_count], strings[-damage_count:]
    head_t, tail_t, whatsapp_t = await asyncio.gather(
        analyzer.translate(head, language), analyzer.translate(tail, language), analyzer.translate(WHATSAPP_TEXTS, language)
    )
    return head_t + tail_t, whatsapp_t


def _damage_count(plan) -> int:
    return sum(1 + len(fix.steps) for fix in plan.already_did)


async def _prewarm_translations() -> None:
    """Translate the shared recovery steps for every language at startup."""
    sample = build_plan(Analysis(verdict="scam", scam_type="other_scam", claimed_identity="", channel="unknown", summary=""))
    strings = plan_strings(sample)
    tail = strings[-_damage_count(sample):]
    for code in SUPPORTED_LANGUAGES:
        if code != "en-IN":
            await analyzer.translate(tail, code)
            await analyzer.translate(WHATSAPP_TEXTS, code)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_prewarm_translations()) if get_settings().gemini_api_key else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Hold On", description="Break the scammer's hook before money or data is lost.", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
limiter = RateLimiter(get_settings().rate_limit_per_minute)
app.include_router(whatsapp_router)
app.include_router(whatsapp_meta_router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def _client_id(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def _rate_limit(request: Request) -> None:
    if not limiter.allow(_client_id(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")


def _language(code: str) -> str:
    return code if code in SUPPORTED_LANGUAGES else "en-IN"


async def run_check(text: str, language: str, image: tuple[bytes, str] | None = None,
                    transcript: str = "", provider: str = "") -> CheckResult:
    """The core pipeline: analyse, pick the fixed plan, translate it, build narration."""
    try:
        analysis = await analyzer.analyze(text, image)
    except analyzer.AnalyzerError as exc:
        log.error("Analysis failed: %s", exc)
        raise HTTPException(status_code=502, detail="We could not check this right now. If someone is asking for money or an OTP, do not send it. Call 1930 for help.") from exc
    links = inspect_all(f"{text} {analysis.extracted_text}", analysis.links)
    analysis = escalate_for_links(analysis, links)
    plan = build_plan(analysis)
    if language != "en-IN":
        translated, whatsapp = await translate_plan_strings(plan_strings(plan), _damage_count(plan), language)
        plan = localize_whatsapp(apply_strings(plan, translated), whatsapp)
    return CheckResult(
        analysis=analysis, plan=plan, language=language,
        transcript=transcript, speech_provider=provider, narration=narration(plan), links=links,
    )


def escalate_for_links(analysis: Analysis, links: list[LinkCheck]) -> Analysis:
    """A deterministic red flag on a link never lets the verdict stay 'likely safe'."""
    if analysis.verdict == "likely_safe" and any(link.risk == "danger" for link in links):
        return analysis.model_copy(update={"verdict": "suspicious", "scam_type": "fake_website_ad"})
    return analysis


@app.get("/api/health")
async def health() -> dict:
    settings = get_settings()
    return {"ok": True, "gemini": bool(settings.gemini_api_key), "gnani": bool(settings.gnani_api_key)}


@app.get("/api/languages")
async def languages() -> dict:
    return SUPPORTED_LANGUAGES


async def _transcribe_upload(audio: UploadFile | None, language: str) -> tuple[str, str]:
    """Validate an uploaded recording and return (transcript, provider); empty if none was sent."""
    if audio is None or not audio.filename:
        return "", ""
    extension = audio.filename.rsplit(".", 1)[-1].lower()
    if extension not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Audio must be WAV, MP3, M4A, OGG, AAC or FLAC.")
    data = await audio.read()
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Recording is too large (max 10 MB).")
    try:
        return await speech.transcribe(data, extension, language)
    except analyzer.AnalyzerError as exc:
        raise HTTPException(status_code=502, detail="We could not hear the recording. Please type it instead.") from exc


@app.post("/api/check", response_model=CheckResult)
async def check(
    request: Request,
    text: str = Form(default=""),
    language: str = Form(default="en-IN"),
    image: UploadFile | None = File(default=None),
    audio: UploadFile | None = File(default=None),
) -> CheckResult:
    """Check a pasted message, a screenshot, or a voice recording."""
    _rate_limit(request)
    language = _language(language)
    text = text.strip()
    if len(text) > MAX_TEXT_CHARS:
        raise HTTPException(status_code=413, detail=f"Message is too long. Keep it under {MAX_TEXT_CHARS} characters.")

    image_part = None
    if image is not None and image.filename:
        if image.content_type not in ALLOWED_IMAGE_TYPES:
            raise HTTPException(status_code=415, detail="Screenshot must be PNG, JPG or WEBP.")
        data = await image.read()
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Screenshot is too large (max 8 MB).")
        image_part = (data, image.content_type)

    transcript, provider = await _transcribe_upload(audio, language)
    text = f"{text}\n{transcript}".strip()

    if not text and image_part is None:
        raise HTTPException(status_code=422, detail="Paste a message, record a call, or add a screenshot.")
    return await run_check(text, language, image_part, transcript, provider)


@app.post("/api/report", response_model=ReportKit)
async def report(request: Request, body: ReportRequest) -> ReportKit:
    """Build the Report Kit: portal fields, bank email and evidence page. No AI call, nothing stored."""
    _rate_limit(request)
    return build_kit(body)


class DetailsOut(BaseModel):
    details: PaymentDetails
    transcript: str = ""


@app.post("/api/report/details", response_model=DetailsOut)
async def report_details(
    request: Request,
    text: str = Form(default=""),
    language: str = Form(default="en-IN"),
    audio: UploadFile | None = File(default=None),
) -> DetailsOut:
    """Let people speak or type payment details (amount, UTR, bank) instead of filling a form."""
    _rate_limit(request)
    transcript, _provider = await _transcribe_upload(audio, _language(language))
    combined = f"{text.strip()[:MAX_TEXT_CHARS]}\n{transcript}".strip()
    if not combined:
        raise HTTPException(status_code=422, detail="Say or type the amount, transaction ID and bank.")
    try:
        details = await analyzer.extract_payment(combined)
    except (analyzer.AnalyzerError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="We could not read the details. Please type them in the boxes.") from exc
    return DetailsOut(details=details, transcript=transcript)


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language: str = "en-IN"


@app.post("/api/speak")
async def speak(request: Request, body: SpeakRequest) -> Response:
    """Read guidance aloud with Gnani. 204 tells the browser to use its own voice."""
    _rate_limit(request)
    audio = await speech.synthesize(body.text, _language(body.language))
    if audio is None:
        return Response(status_code=204)
    return Response(content=audio, media_type="audio/wav")


class SmsIn(BaseModel):
    sender: str = Field(default="Unknown", max_length=40, alias="from")
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    language: str = "en-IN"

    model_config = {"populate_by_name": True}


@app.post("/api/sms")
async def sms_webhook(request: Request, body: SmsIn, token: str = "") -> JSONResponse:
    """Webhook for a phone automation (e.g. MacroDroid) that forwards each incoming SMS."""
    expected = get_settings().sms_webhook_token
    supplied = request.headers.get("x-webhook-token", token)
    if not expected or not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid webhook token.")
    _rate_limit(request)
    result = await run_check(f"SMS from {body.sender}:\n{body.text}", _language(body.language))
    item = feed.add(body.sender, body.text, result, source="phone")
    return JSONResponse({"id": item["id"], "verdict": result.analysis.verdict, "headline": result.plan.headline})


class DemoSmsIn(BaseModel):
    sender: str = Field(default="VM-ALERTS", max_length=40)
    text: str = Field(min_length=1, max_length=1000)
    language: str = "en-IN"


@app.post("/api/sms/demo")
async def sms_demo(request: Request, body: DemoSmsIn) -> JSONResponse:
    """Lets visitors push a sample SMS into the live feed without a phone."""
    _rate_limit(request)
    result = await run_check(f"SMS from {body.sender}:\n{body.text}", _language(body.language))
    item = feed.add(body.sender, body.text, result, source="demo")
    return JSONResponse({"id": item["id"]})


@app.get("/api/sms/feed")
async def sms_feed(since: float = 0.0) -> dict:
    return {"items": feed.list(since)}


def _page(name: str):
    async def handler() -> FileResponse:
        return FileResponse(STATIC_DIR / name)
    return handler


for route, filename in PAGES.items():
    app.add_api_route(route, _page(filename), methods=["GET"], include_in_schema=False)
