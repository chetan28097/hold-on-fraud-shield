"""Script validation for translations, WAV chunking for Gnani, and translation retry."""

from __future__ import annotations

import asyncio
import io
import wave

from app import analyzer, speech
from app.scripts import script_ok


def test_correct_scripts_pass():
    assert script_ok("रुकिए। असली पुलिस फोन पर कभी पैसे नहीं मांगती।", "hi-IN")
    assert script_ok("ਰੁਕੋ। ਅਸਲੀ ਪੁਲਿਸ ਕਦੇ ਵੀ ਫੋਨ ਕਾਲ 'ਤੇ ਪੈਸੇ ਨਹੀਂ ਮੰਗਦੀ।", "pa-IN")
    assert script_ok("1930 ಗೆ ಕರೆ ಮಾಡಿ", "kn-IN")


def test_brand_names_and_numbers_may_stay_latin():
    assert script_ok("cybercrime.gov.in", "ta-IN")
    assert script_ok("WhatsApp", "gu-IN")
    assert script_ok("Maine OTP", "hi-IN")  # too short to judge


def test_romanized_sentence_fails():
    assert not script_ok("Maine pehle hi paise bhej diye hain", "hi-IN")


def test_mixed_foreign_script_fails():
    assert not script_ok("ನಿಲ್ಲಿಸಿ. ಅ আসল ಪೊಲೀಸ್", "kn-IN")  # Bengali word in Kannada
    assert not script_ok("अटके जाओ. સાચા પોલીસ", "gu-IN")  # Devanagari in Gujarati
    assert not script_ok("मैं पैसे भेज दिते हन।", "pa-IN")  # Devanagari instead of Gurmukhi


def test_english_always_ok():
    assert script_ok("Stop. Hang up now.", "en-IN")


def _wav(seconds: float, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x00" * int(seconds * rate))
    return buffer.getvalue()


def _duration(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as clip:
        return clip.getnframes() / clip.getframerate()


def test_long_wav_is_split_under_gnani_limit():
    chunks = speech.wav_chunks(_wav(70))
    assert len(chunks) == 3
    assert all(_duration(c) <= 29 for c in chunks)
    assert round(sum(_duration(c) for c in chunks)) == 70


def test_short_wav_and_non_wav_are_untouched():
    short = _wav(10)
    assert speech.wav_chunks(short) == [short]
    assert speech.wav_chunks(b"ID3 not a wav") == [b"ID3 not a wav"]


def test_translate_retries_bad_strings_and_falls_back_to_english(monkeypatch):
    analyzer._translation_cache.clear()
    calls = []

    async def fake_generate(contents, config, models=None):
        calls.append(models)
        sent = __import__("json").loads(contents[-1])
        if models is None:  # first pass: one good, one romanized, one wrong script
            return '["रुकिए", "Ruk jaiye abhi turant", "ਰੁਕੋ ਜੀ ਹੁਣੇ"]'
        # retry only receives the two bad strings; fixes one of them
        assert len(sent) == 2
        return '["अभी रुक जाइए", "Still wrong here"]'

    monkeypatch.setattr(analyzer, "_generate", fake_generate)
    result = asyncio.run(analyzer.translate(["Stop", "Stop right now", "Stop right now please"], "hi-IN"))
    assert result == ["रुकिए", "अभी रुक जाइए", "Stop right now please"]
    assert len(calls) == 2
    assert ("hi-IN", ("Stop", "Stop right now", "Stop right now please")) not in analyzer._translation_cache


def test_streaming_wav_header_with_placeholder_length_is_split():
    # Gnani TTS writes 0xFFFFFFFF as the data length, as streaming encoders do.
    data = bytearray(_wav(40))
    data[40:44] = b"\xff\xff\xff\xff"
    chunks = speech.wav_chunks(bytes(data))
    assert len(chunks) == 2
    assert round(sum(_duration(c) for c in chunks)) == 40
