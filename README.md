# Hold On

**Break the scammer's hook before any money or data is lost.**

Hold On helps people who are being pressured right now by a scam call, SMS, WhatsApp message, fake website or video call. They paste the message, record what the caller says, or upload a screenshot. Hold On identifies who the scammer is pretending to be and which pressure tricks they are using, then gives five clear actions, read aloud in the person's own language.

Built for PromptWars x Quad Bengaluru, theme **Fraud Shield: Fighting AI-Powered Scams**.

## Chosen vertical

**Fraud Shield: Fighting AI-Powered Scams**, the **hook** stage. The persona is the person who is being pressured right now: a scared parent on a "digital arrest" video call, a student sent a fake job offer, someone holding a "bank KYC" SMS. The assistant's job is to stop them before they pay, share an OTP or stay silent.

## Approach and logic

1. **Read the situation in any form.** Typed or pasted text, a screenshot, or speech in 10 Indian languages (Gnani Vachana STT, Gemini as fallback).
2. **Understand it, but don't decide alone.** Gemini returns a fixed JSON schema: verdict (`scam` / `suspicious` / `likely_safe`), who the sender claims to be, what they want (money, OTP, app install, secrecy), and the pressure tactics with exact quotes. Code checks links against known patterns.
3. **Rules pick the actions, not the model.** `app/playbooks.py` turns the scam type and the `asks_for` list into five fixed steps with real helplines (1930, 112, cybercrime.gov.in, Chakshu, the real bank number). Instructions that could cost money are never generated freely.
4. **Fit the answer to the user.** It's translated into the chosen language and checked for the right Unicode script (otherwise retried, then English). It's read aloud, and folded so step 1 is all a panicking person sees first.
5. **Act on it, not just inform.** One-tap call 1930/112, a WhatsApp message to family, and a **Report Kit** if money was lost. The kit is a pre-filled bank email, cybercrime.gov.in fields to copy, and a 1930 script to read out.

## Assumptions

- The user has a phone browser and internet. No app install or sign-up is required.
- Gemini (`gemini-3.5-flash-lite`, fallback `gemini-3.5-flash`) and Gnani are reachable. If speech fails, typing and screenshots still work.
- We do **not** detect whether a voice or face is AI-generated: that is unreliable. We judge what the message *asks for*, which a deepfake cannot hide.
- Helplines and portals are Indian (1930, 112, cybercrime.gov.in, Sanchar Saathi Chakshu) and correct as of December 2026.
- Report Kit fields follow the public cybercrime.gov.in form. We fill text for the user to paste; we never submit forms or contact banks on their behalf.
- Nothing the user sends is stored. Checks are processed in memory, and rate limits protect the API keys.
- The WhatsApp bot runs on a Vonage sandbox and a Meta test number, so only joined or verified numbers can use it today.

## The problem and our stage

Scams in India no longer look like scams: a "CBI officer" on video, a "bank" SMS, a voice that sounds exactly like your son. The brief splits a scam into two stages, the approach and the hook. **Hold On focuses on the hook**: the moment a scared, rushed person is being pushed to pay, share an OTP or stay silent.

We deliberately do **not** try to detect whether a voice or face is AI-generated. That is unreliable and easy to beat. Instead we break the hook: stop, check with the real person or institution, protect accounts, tell family, report.

## Who it is for

Elderly parents, first-time smartphone users, students and job seekers. Design choices that follow from that:

- Large text, one primary action per screen, high contrast, works in light and dark mode.
- No sign-up and nothing to install. Works in any phone browser.
- Guidance spoken aloud in 10 Indian languages (English, Hindi, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Gujarati, Punjabi).
- Buttons that act: call 1930 or 112, open WhatsApp with a ready message to family, open Chakshu to report.

## What it does

| Input | How |
|---|---|
| Pasted SMS, WhatsApp or email text | Analysed directly |
| Voice recording (up to 30 s) or call audio file | Transcribed by **Gnani Vachana** speech-to-text (Gemini as fallback) |
| Screenshot of a chat, fake website, ad or video call | Read by **Gemini** multimodal |
| SMS arriving on a phone, in real time | A phone automation (MacroDroid) posts each SMS to `/api/sms` |

Every result has the same five actions:

1. **Stop**: hang up, with the exact sentence to say.
2. **Check the truth**: what the real police, bank or courier never does, and how to contact the real one (or the real family member).
3. **Protect yourself**: "I already shared an OTP / installed an app / paid", each with exact recovery steps.
4. **Tell someone you trust**: one tap opens WhatsApp with a ready message.
5. **Report it**: Chakshu (Sanchar Saathi), the 1930 helpline, cybercrime.gov.in.

Scam types with dedicated plans: fake police, CBI and digital arrest; bank and KYC; courier and parcel; job and investment offers; cloned voice of a relative; fake websites and ads; plus a general plan.

## How AI is used safely

- **Gemini** extracts facts only, into a strict JSON schema: verdict, scam type, claimed identity, what they ask for, and each pressure tactic with the exact quote as evidence.
- **The safety advice is written by people** in `app/playbooks.py`. The model chooses which plan applies; it never invents advice, phone numbers or links.
- **Gemini translates** the fixed plan into the user's language (cached, since plans are fixed text).
- **Gnani Vachana** turns speech into text and the plan into natural Indian-language speech. If Gnani is unavailable, Gemini transcribes and the browser speaks.
- Message content is treated as untrusted data; the prompt tells the model to ignore instructions inside it.

## Architecture

```
Browser (landing, /check)
   │  text / screenshot / WAV recording
   ▼
FastAPI (app/main.py)
   ├─ speech.py    Gnani STT and TTS (fallbacks: Gemini, browser voice)
   ├─ analyzer.py  Gemini structured analysis and translation
   ├─ playbooks.py human-written five-step action plans
   └─ sms_feed.py  in-memory live SMS feed (masked numbers)
   ▲
Phone automation (MacroDroid) ── POST /api/sms?token=...
```

## Security and privacy

- API keys only in environment variables; `.env` is git-ignored.
- SMS webhook protected by a shared token (constant-time comparison).
- Per-client rate limiting, input size and type limits, security headers.
- All model output rendered with `textContent` (no HTML injection).
- Nothing is written to disk. The live SMS feed keeps the last 25 items in memory with phone numbers masked.

## Run locally

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; use source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env            # add your Gemini and Gnani keys
uvicorn app.main:app --reload
```

Open http://localhost:8000.

## Tests

```bash
pytest -q
```

Tests mock Gemini and Gnani and cover the action plans, translation mapping, input validation, the webhook token, the live feed, rate limiting and the pages.

## Forward SMS from a phone (Android, optional)

1. Install MacroDroid. Trigger: **SMS Received**.
2. Action: **HTTP Request**, POST to `https://<your-deployment>/api/sms?token=<SMS_WEBHOOK_TOKEN>`.
3. JSON body: `{"from": "[sms_number]", "text": "[sms_message]"}`.
4. Each SMS is checked as it arrives (`GET /api/sms/feed` returns the results). The live page is paused for now.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/check` | Multipart: `text`, `language`, optional `image`, optional `audio`. Returns analysis and plan |
| POST | `/api/speak` | `{text, language}`. Returns WAV from Gnani, or 204 to use the browser voice |
| POST | `/api/sms` | Webhook for forwarded SMS. Requires token |
| POST | `/api/sms/demo` | Push a sample SMS into the live feed |
| GET | `/api/sms/feed` | Live feed items, optional `since` timestamp |
| GET | `/api/health` | Health check |

## What's next

- An Android companion app that checks every SMS automatically.
- Banks triggering the same "check with the real person" flow on large payments to new payees.
- A scam network map linking reported numbers, links and UPI IDs, so one report protects the next person.
