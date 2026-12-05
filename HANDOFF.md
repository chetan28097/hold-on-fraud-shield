# Hold On: handoff for other sessions

Read this before touching the repo. Last updated 2026-12-05 ~12:00 IST.

## Context

- Event: **PromptWars x Quad Bengaluru** (Hack2Skill + Google for Developers), Saturday 5 Dec 2026. Solo, any AI tool, no pre-built projects.
- Brief: "Fraud Shield: Fighting AI-Powered Scams". Pick one stage of a scam, **the approach** (how it reaches you) or **the hook** (trust + panic), and build an AI solution that helps people spot and stop it **before any money or data is lost**. Users: elderly, first-time smartphone users, students, job seekers; scared and rushed. **Project must be in English** (Hack2Skill's AI evaluates the submission).
- Submission on Hack2Skill by **2:00 PM**: public GitHub repo, deployed link, LinkedIn post. 2 attempts, the latest counts.
- Top 10 pitch to jury at 3:00 PM.

## The product

**Hold On**: we chose **the hook**. A person being pressured pastes the message, records what the caller says, uploads a screenshot, or has SMS forwarded live from their phone. We return:

1. Verdict + who the scammer pretends to be + each pressure trick with the exact quote as evidence.
2. A fixed five-step action plan: **Stop** (with a sentence to say), **Check the truth**, **Protect yourself** ("I already shared an OTP / paid / installed an app" with recovery steps), **Tell someone you trust** (WhatsApp prefilled), **Report** (Chakshu, 1930, cybercrime.gov.in).
3. Everything translated into the user's language (10 Indian languages) and read aloud (Gnani TTS).

Key product decision: **we do not detect AI voices/faces.** We break the hook and push verification with the real person/institution. **Safety advice is human-written** (`app/playbooks.py`); the model only classifies and extracts evidence.

Recovery after money is lost and the scam network graph are **out of scope for today** (brief says "before money is lost"); graph is a "what's next" slide.

## Stack and layout

Python 3.12+ (local venv is 3.14), FastAPI, plain HTML/CSS/JS (no build step), deployed on Render.

```
app/
  main.py       FastAPI app, routes, run_check() pipeline, rate limit, security headers, page routes
  analyzer.py   Gemini: analyze() -> Analysis (structured JSON schema), transcribe(), translate() with cache
  speech.py     Gnani Vachana STT (/stt/v3, prisma-v3.0) and TTS (/api/v1/tts/inference, timbre-v3.0)
  playbooks.py  Human-written action plans per scam type; build_plan(), plan_strings()/apply_strings() for translation, narration()
  models.py     Pydantic models: Analysis, Tactic, ActionPlan, ActionStep, ActionButton, DamageFix, CheckResult
  sms_feed.py   In-memory live SMS feed (last 25, numbers masked)
  ratelimit.py  Per-client sliding window limiter
  config.py     Settings from env, supported languages, size limits
static/         index.html (landing), check.html, live.html, css/app.css, js/*.js (ES modules)
tests/test_api.py  20 tests, Gemini/Gnani mocked
render.yaml     Render blueprint
```

### Core pipeline (reuse this, do not duplicate it)

```python
from app.main import run_check
result: CheckResult = await run_check(text, language_code, image=(bytes, mime) | None)
# result.analysis (verdict, scam_type, claimed_identity, asks_for, tactics...)
# result.plan (headline, steps[5], already_did[...]) already translated
# result.narration  short text to speak
```
Speech: `from app import speech` -> `await speech.transcribe(audio_bytes, "wav"|"mp3"|"ogg"|..., lang)` returns `(text, provider)`; `await speech.synthesize(text, lang)` returns WAV bytes or None.

Language codes: `en-IN hi-IN kn-IN ta-IN te-IN ml-IN mr-IN bn-IN gu-IN pa-IN`.

### API

| Method | Path | Notes |
|---|---|---|
| POST | /api/check | multipart: text, language, image (png/jpg/webp), audio (wav/mp3/m4a/ogg/aac/flac, Gnani max 30 s) |
| POST | /api/speak | JSON {text, language} -> audio/wav, or 204 = use browser voice |
| POST | /api/sms | MacroDroid webhook. JSON {"from": "...", "text": "..."}; token via `?token=` or header `X-Webhook-Token` |
| POST | /api/sms/demo | JSON {sender, text}; pushes a sample into the feed (no token) |
| GET | /api/sms/feed?since= | live feed |
| GET | /api/health | {ok, gemini, gnani} |

### Env vars (`.env` locally, Render dashboard in prod; never commit)

`GEMINI_API_KEY`, `GNANI_API_KEY`, `SMS_WEBHOOK_TOKEN` (Render generates it), optional `GEMINI_MODEL` (default `gemini-3.5-flash-lite`, fastest; `gemini-3.8-flash` was ~30 s so avoid), `GEMINI_FALLBACK_MODEL` (`gemini-3.5-flash`), `GNANI_TTS_VOICE` (`Shivani`), `RATE_LIMIT_PER_MINUTE`.

Facts verified live: Gnani auth header `X-API-Key-ID: <key>`; STT returns `{"transcript": ...}`; TTS returns raw WAV bytes. Gnani does not accept WEBM, so the browser records 16 kHz WAV (`static/js/recorder.js`). `gemini-2.5-*` models are no longer available to this key. Gemini 3.x flash-lite needs `thinking_level="minimal"`; 3.x flash supports `"low"`, not `"minimal"`.

## Run, test

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
.venv/Scripts/python -m pytest -q
```
On Windows print Unicode with `PYTHONIOENCODING=utf-8`.

## Status

- Done: backend, three pages, Gnani + Gemini wired and tested live, 20 tests passing, 4 local commits.
- **Not pushed yet**: the agent's `gh repo create` was blocked by permissions. Owner runs: `gh repo create hold-on-fraud-shield --public --source=. --remote=origin --push` (GitHub user `chetan28097`).
- **Not deployed yet**: Render Blueprint from the repo, add GEMINI_API_KEY and GNANI_API_KEY in Render.
- In progress in the main session: UI redesign (static/ only) and product improvements.

## Work split across sessions (avoid edit conflicts)

| Session | Owns | Do not touch |
|---|---|---|
| Main (product/UI) | `static/**`, `app/playbooks.py`, `app/analyzer.py` | |
| WhatsApp agent + production setup | new `app/whatsapp.py`, new tests `tests/test_whatsapp.py`, deploy config (`render.yaml`, Dockerfile if any), env docs | Keep `main.py` changes to a single `app.include_router(...)` line plus imports |
| MacroDroid setup | phone config only, maybe README section | No code changes needed: webhook exists |

Pull/rebase before committing. Commit in small logical commits (feat/fix/docs/test). **Never add Claude as author or co-author, no "Generated with Claude" lines.**

## WhatsApp agent: suggested design

- Meta WhatsApp Cloud API (test number allows up to 5 verified recipients; fine for demo) or Twilio WhatsApp sandbox (faster to set up).
- `GET /api/whatsapp/webhook` verification (hub.challenge with `WHATSAPP_VERIFY_TOKEN`), `POST` for messages. Verify `X-Hub-Signature-256` with the app secret.
- Text message -> `run_check(text, lang)`; voice note (OGG/Opus) -> download media -> `speech.transcribe(bytes, "ogg", lang)` (Gnani accepts OGG) -> `run_check`; image -> `run_check("", lang, image=(bytes, mime))`.
- Reply: headline + the five steps as short text; optionally a TTS voice note via `speech.synthesize`. Respond 200 to Meta fast and process in a background task (checks take 8-20 s).
- Language: a simple command like "language hindi", stored per sender in memory.
- Feature idea that matches the product: **family check**. User says "my son Rohan called asking for money"; the bot messages the saved family contact "Did you just ask for money?" with Yes/No buttons and reports back. Requires template messages outside the 24 h window.
- Feed WhatsApp checks into `sms_feed.feed.add(...)` with `source="whatsapp"` so they show on /live.

## MacroDroid setup

Trigger **SMS Received** (for the demo, restrict to the friend's number so real OTPs are never forwarded). Action **HTTP Request** POST `https://<render-url>/api/sms?token=<SMS_WEBHOOK_TOKEN>`, content type JSON, body `{"from": "[sms_number]", "text": "[sms_message]"}` (insert the magic-text variables via MacroDroid's picker). Allow background running and disable battery optimisation. Test with a friend's SMS and watch `/live`.

## Pitch notes

Problem → "we don't guess if the voice is AI, we break the hook" → live SMS from a friend's phone appears on /live with voice → Hindi digital-arrest recording → cloned-voice family example with WhatsApp check → what's next (Android app, banks triggering the check on big payments, scam network graph).
