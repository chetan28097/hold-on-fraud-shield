"""Speech in and out with Gnani Vachana, with Gemini (in) and the browser (out) as fallbacks."""

from __future__ import annotations

import asyncio
import io
import logging
import struct
import wave

import httpx

from app import analyzer
from app.config import SUPPORTED_LANGUAGES, get_settings

log = logging.getLogger(__name__)

GNANI_BASE = "https://api.vachana.ai"
GNANI_STT_PATH = "/stt/v3"
GNANI_TTS_PATH = "/api/v1/tts/inference"
GNANI_STT_EXTENSIONS = {"wav", "mp3", "ogg", "flac", "aac", "m4a"}
AUDIO_MIME = {
    "wav": "audio/wav",
    "mp3": "audio/mp3",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "aac": "audio/aac",
    "flac": "audio/flac",
}
TTS_MAX_CHARS = 2000
# Gnani allows one active request per key, so calls are queued.
_gnani_lock = asyncio.Lock()
# (model, voice) attempts in order. Gnani TTS sometimes returns 500 "No audio generated"; a retry usually works.
TTS_ATTEMPTS = (("timbre-v3.0", None), ("timbre-v3.0", None), ("timbre-v2.5", "Nalini"))
RETRY_DELAY_SECONDS = 0.6
# Gnani STT rejects audio over 30 seconds, so long WAV recordings are sent in pieces.
MAX_CHUNK_SECONDS = 28
# Bounds the wait on very long call recordings; scams reveal themselves in the first minutes.
MAX_CHUNKS = 6


def wav_chunks(audio: bytes) -> list[bytes]:
    """Split a PCM WAV into pieces Gnani accepts. Anything else is returned as one piece."""
    try:
        with wave.open(io.BytesIO(audio)) as clip:
            channels, width, rate = clip.getnchannels(), clip.getsampwidth(), clip.getframerate()
            frames_per_chunk = rate * MAX_CHUNK_SECONDS
            if clip.getnframes() <= frames_per_chunk:
                return [audio]
            chunks = []
            while frames := clip.readframes(frames_per_chunk):
                buffer = io.BytesIO()
                with wave.open(buffer, "wb") as out:
                    out.setnchannels(channels)
                    out.setsampwidth(width)
                    out.setframerate(rate)
                    out.writeframes(frames)
                chunks.append(buffer.getvalue())
            return chunks
    except (wave.Error, EOFError, struct.error, ValueError) as exc:
        log.info("Could not split WAV, sending it whole: %s", exc)
        return [audio]


async def _gnani_stt(audio: bytes, extension: str, language_code: str) -> str:
    key = get_settings().gnani_api_key
    if not key or extension not in GNANI_STT_EXTENSIONS:
        return ""
    lang = language_code if language_code in SUPPORTED_LANGUAGES else "indic-auto"
    if lang == "en-IN":
        lang = "en-IN,hi-IN"  # Indian English calls are often mixed with Hindi
    pieces = wav_chunks(audio) if extension == "wav" else [audio]
    if len(pieces) > MAX_CHUNKS:
        log.info("Recording has %s pieces, transcribing the first %s", len(pieces), MAX_CHUNKS)
        pieces = pieces[:MAX_CHUNKS]
    transcripts = []
    async with _gnani_lock, httpx.AsyncClient(timeout=45) as client:
        for piece in pieces:
            response = await client.post(
                GNANI_BASE + GNANI_STT_PATH,
                headers={"X-API-Key-ID": key},
                files={"audio_file": (f"audio.{extension}", piece, AUDIO_MIME[extension])},
                data={"model": "prisma-v3.0", "language_code": lang, "format": "codemix"},
            )
            if response.status_code != 200:
                log.warning("Gnani STT returned %s: %s", response.status_code, response.text[:300])
                return ""
            transcripts.append(str(response.json().get("transcript", "")).strip())
    return " ".join(t for t in transcripts if t)


async def transcribe(audio: bytes, extension: str, language_code: str) -> tuple[str, str]:
    """Return (transcript, provider). Tries Gnani first, then Gemini."""
    try:
        text = await _gnani_stt(audio, extension, language_code)
        if text:
            return text, "gnani"
    except httpx.HTTPError as exc:
        log.warning("Gnani STT failed: %s", exc)
    text = await analyzer.transcribe(audio, AUDIO_MIME.get(extension, "audio/wav"), language_code)
    return text, "gemini"


async def synthesize(text: str, language_code: str) -> bytes | None:
    """Return WAV bytes from Gnani TTS, or None so the browser can speak instead."""
    settings = get_settings()
    if not settings.gnani_api_key or not text.strip():
        return None
    language = language_code if language_code in SUPPORTED_LANGUAGES else "en-IN"
    async with _gnani_lock, httpx.AsyncClient(timeout=45) as client:
        for attempt, (model, voice) in enumerate(TTS_ATTEMPTS):
            if attempt:
                await asyncio.sleep(RETRY_DELAY_SECONDS)
            payload = {
                "text": text[:TTS_MAX_CHARS],
                "voice": voice or settings.gnani_tts_voice,
                "model": model,
                "language": language,
                "audio_config": {"sample_rate": 24000, "container": "wav"},
            }
            try:
                response = await client.post(
                    GNANI_BASE + GNANI_TTS_PATH,
                    headers={"X-API-Key-ID": settings.gnani_api_key},
                    json=payload,
                )
            except httpx.HTTPError as exc:
                log.warning("Gnani TTS attempt %s failed: %s", attempt + 1, exc)
                continue
            if response.status_code == 200 and response.content:
                return response.content
            log.warning("Gnani TTS attempt %s returned %s: %s", attempt + 1, response.status_code, response.text[:200])
    return None
