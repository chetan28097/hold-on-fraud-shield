# Hold On: handoff for other sessions

Read this before touching the repo. Last updated 2026-12-05 (main session: Report Kit, language fixes, live page removed, WhatsApp button).

## Context

- Event: **PromptWars x Quad Bengaluru** (Hack2Skill + Google for Developers), Saturday 5 Dec 2026. Solo, any AI tool, no pre-built projects.
- Brief: "Fraud Shield: Fighting AI-Powered Scams". Pick one stage of a scam, **the approach** (how it reaches you) or **the hook** (trust + panic), and build an AI solution that helps people spot and stop it **before any money or data is lost**. Users: elderly, first-time smartphone users, students, job seekers; scared and rushed. **Project must be in English** (Hack2Skill's AI evaluates the submission).
- Submission on Hack2Skill by **2:00 PM**: public GitHub repo, deployed link, LinkedIn post. 2 attempts, the latest counts.
- Top 10 pitch to jury at 3:00 PM.

## The product

**Hold On**: we chose **the hook**. A person being pressured pastes the message, speaks what the caller said, uploads a screenshot or call recording, or forwards it to the WhatsApp bot. We return:

1. Verdict + who the scammer pretends to be + each pressure trick with the exact quote as evidence.
2. A fixed five-step action plan: **Stop** (with a sentence to say), **Check the truth**, **Protect yourself** ("I already shared an OTP / paid / installed an app" with recovery steps), **Tell someone you trust** (WhatsApp prefilled), **Report** (Chakshu, 1930, cybercrime.gov.in).
3. Everything translated into the user's language (10 Indian languages) and read aloud (Gnani TTS).
4. **Report Kit** (`app/report.py`, `static/js/report.js`): asks "Did you send any money?", takes amount / UTR / bank by voice or typing (`/api/report/details`, Gemini extracts), then gives cybercrime.gov.in fields in portal order with Copy buttons, a bank fraud email opened in the user's own mail app (mailto, no To address), and a fact sheet for the 1930 call. We never submit or store anything: the portal needs the victim's OTP + CAPTCHA.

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
  report.py     Report Kit builder (portal fields, bank email, evidence) and PaymentDetails
  scripts.py    Checks translated text is in the right script (retry, else English)
  whatsapp.py   WhatsApp bot (Vonage sandbox)
  sms_feed.py   In-memory SMS feed (last 25, numbers masked); the /live page was removed, API kept
  ratelimit.py  Per-client sliding window limiter
  config.py     Settings from env, supported languages, size limits
static/         index.html (landing), check.html, css/app.css, js/*.js (ES modules)
tests/          test_api, test_report, test_languages, test_whatsapp (Gemini/Gnani/Vonage mocked)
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
| GET | /api/sms/feed?since= | SMS feed (no page uses it now) |
| POST | /api/report | JSON {analysis, message, details} -> Report Kit. No AI call |
| POST | /api/report/details | multipart text/audio/language -> {details: amount, transaction_id, when, bank, method, scammer_account} |
| GET | /api/health | {ok, gemini, gnani} |
| POST | /api/whatsapp | Vonage inbound webhook (JSON, HS256 JWT signed). Answers 200 at once, replies in background |
| POST | /api/whatsapp/status | Vonage delivery receipts; accepted and ignored |
| GET | /api/whatsapp/link | `{available, url, number, join_message}`: wa.me link with the sandbox passphrase prefilled, for a "Check on WhatsApp" button |

### Env vars (`.env` locally, Render dashboard in prod; never commit)

`GEMINI_API_KEY`, `GNANI_API_KEY`, `SMS_WEBHOOK_TOKEN` (Render generates it), WhatsApp: `VONAGE_API_KEY`, `VONAGE_API_SECRET`, `VONAGE_SIGNATURE_SECRET`, `VONAGE_SANDBOX_PASSPHRASE` (all four already in local `.env`; must be added in Render too), optional `GEMINI_MODEL` (default `gemini-3.5-flash-lite`, fastest; `gemini-3.8-flash` was ~30 s so avoid), `GEMINI_FALLBACK_MODEL` (`gemini-3.5-flash`), `GNANI_TTS_VOICE` (`Shivani`), `RATE_LIMIT_PER_MINUTE`.

Facts verified live: Gnani auth header `X-API-Key-ID: <key>`; STT returns `{"transcript": ...}`; TTS returns raw WAV bytes. Gnani does not accept WEBM, so the browser records 16 kHz WAV (`static/js/recorder.js`). `gemini-2.5-*` models are no longer available to this key. Gemini 3.x flash-lite needs `thinking_level="minimal"`; 3.x flash supports `"low"`, not `"minimal"`.

## Run, test

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
.venv/Scripts/python -m pytest -q
```
On Windows print Unicode with `PYTHONIOENCODING=utf-8`.

## Status

- Done: backend, landing + check pages (Anek type, indigo/marigold), voice in/out, Report Kit, WhatsApp bot, WhatsApp buttons. Live SMS page removed.
- Verified end to end in all 10 languages: text check, translation (script-checked), Gnani read-aloud, and spoken scam -> Gnani STT -> scam verdict. Long WAV recordings are split into 28 s pieces for Gnani's 30 s limit.
- All work is committed locally. **Not pushed yet, no git remote.** Owner runs: `gh repo create hold-on-fraud-shield --public --source=. --remote=origin --push`. `.env` is git-ignored.
- **Not deployed yet**: Render Blueprint from the repo, then add every env var listed above. Render auto-deploys on each push to `main` (2-5 min on free plan; free plan sleeps after ~15 min idle, first hit ~50 s, so open the site before the pitch and do not push right before presenting).
- Local dev on Windows: `uvicorn --reload` sometimes hangs mid-reload; restart without `--reload` if changes do not show.

## Work split across sessions (avoid edit conflicts)

| Session | Owns | Do not touch |
|---|---|---|
| Main (product/UI) | `static/**`, `app/playbooks.py`, `app/analyzer.py` | |
| WhatsApp agent + production setup | new `app/whatsapp.py`, new tests `tests/test_whatsapp.py`, deploy config (`render.yaml`, Dockerfile if any), env docs | Keep `main.py` changes to a single `app.include_router(...)` line plus imports |
| MacroDroid setup | phone config only, maybe README section | No code changes needed: webhook exists |

Pull/rebase before committing. Commit in small logical commits (feat/fix/docs/test). **Never add Claude as author or co-author, no "Generated with Claude" lines.**

## WhatsApp: what exists and what is left

**Built and committed** (`1cb5542`, `95431ed`): `app/whatsapp.py` + `tests/test_whatsapp.py`, one `include_router` line in `main.py`.
Provider is the **Vonage Messages API Sandbox** (basic auth with API key/secret, endpoint `https://messages-sandbox.nexmo.com/v1/messages`, sandbox number `14157386102`, passphrase on the Vonage sandbox page; set it as `VONAGE_SANDBOX_PASSPHRASE`, never write it in the repo).

- Inbound: Vonage POSTs JSON to `/api/whatsapp`. Auth = HS256 JWT in `Authorization: Bearer` signed with `VONAGE_SIGNATURE_SECRET`, `payload_hash` checked against the body (optional fallback: `?token=` matching `WHATSAPP_WEBHOOK_TOKEN`). Duplicate `message_uuid`s are dropped.
- Flow: answer 200 immediately -> send "checking" -> `run_check` in background -> one reply (verdict, who they pretend to be, tricks with quotes, 5 steps). Text, voice note (`audio.url` -> `speech.transcribe`), screenshot (`image.url`, caption used as text). Commands: `hi`/`help`/`join ...` -> welcome; `hindi`, `kannada`... -> reply language; `already paid` -> recovery steps. Results go to `/live` with `source="whatsapp"`.
- Media downloads only from Vonage/WhatsApp/AWS hosts (no credentials needed, URLs valid 48 h).
- **Unverified assumption:** Vonage does not document the WhatsApp inbound field names. Parsing assumes `from`, `message_uuid`, `message_type`, `text`, `image.url`/`audio.url`. The webhook logs the field names of each real message (`WhatsApp inbound fields: [...]` in Render logs): check them on the first live message.
- Sandbox limits: **100 messages/month**, 1 msg/s. Each check uses 2 (ack + result), so ~50 checks. Every person must send the passphrase once before the bot can talk to them (the wa.me link prefills it; they tap Send). Official docs state no cap on joined numbers; some third-party tutorials say 5. Unproven either way.
- No voice-note replies: WhatsApp does not accept the WAV that Gnani returns.

**To go live (in order):**
1. Owner joins the sandbox from their phone (send the passphrase from the sandbox page to +1 415 738 6102).
2. Push to GitHub, deploy on Render, add the 4 `VONAGE_*` vars in Render.
3. dashboard.vonage.com -> Messaging -> Sandbox -> Webhooks: Inbound `https://<render-url>/api/whatsapp`, Status `https://<render-url>/api/whatsapp/status`, Save.
4. Send a scam message from the joined phone; check the reply and the logged field names.
5. Done: "Check on WhatsApp" buttons on the landing and check pages (`static/js/whatsapp-link.js`) appear only when `/api/whatsapp/link` says available.

**Meta (official) backup, Samrat Innovations portfolio:**
- A Meta test app with an approved test number exists (IDs kept out of the repo; see the Meta dashboard). A template test message was **delivered** to the owner's phone; screenshot it for a backup slide (crop the access token).
- Sending works; receiving does not yet: the app is **unpublished** (needs a privacy policy URL) and the bot has no Meta webhook code. Stage 2 after Render is live: add a Meta adapter (GET `hub.challenge` verify, `X-Hub-Signature-256` with app secret, Graph `/{phone-id}/messages` send), a `/privacy` page, publish the app, set its webhook. Test numbers only reach 5 manually verified recipients, so this is a backup, not the jury path.
- The temporary access token generated at ~13:30 expires after 24 h.

**Dead ends (do not retry today):**
- **The other Meta portfolio**: Meta disabled both its WhatsApp accounts (the new one and the test one) under the Commerce Policy. A review can be requested; it takes days. No real number is attached to it.
- **Twilio**: the new trial console only allows one verified tester at a time and hides webhook settings behind a paid upgrade.
- **Samrat Innovations** business verification was rejected, so a public (non-test) Meta number is not possible there either.

Pitch line: "Hold On is on WhatsApp: the bot runs on our sandbox today, the official Meta Cloud API test number already delivers, a public number is waiting on Meta business verification."

## MacroDroid setup

Trigger **SMS Received** (for the demo, restrict to the friend's number so real OTPs are never forwarded). Action **HTTP Request** POST `https://<render-url>/api/sms?token=<SMS_WEBHOOK_TOKEN>`, content type JSON, body `{"from": "[sms_number]", "text": "[sms_message]"}` (insert the magic-text variables via MacroDroid's picker). Allow background running and disable battery optimisation. Results land in `GET /api/sms/feed` (the /live page was removed for now).

## Pitch notes

Problem → "we don't guess if the voice is AI, we break the hook" → Hindi digital-arrest call spoken into /check, answer read aloud in Hindi → cloned-voice family example with the WhatsApp check → "already paid" Report Kit (spoken details become a bank email and cybercrime form in seconds) → same check on WhatsApp → what's next (Android app, banks triggering the check on big payments, scam network graph).
