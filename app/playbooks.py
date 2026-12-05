"""Fixed, human-written action plans.

The AI decides WHICH plan applies and finds the evidence. The safety advice itself
is written here by hand, so it is always correct and never invented by a model.
"""

from __future__ import annotations

from urllib.parse import quote

from app.models import ActionButton, ActionPlan, ActionStep, Analysis, DamageFix, ScamType

CYBER_HELPLINE = "1930"
EMERGENCY = "112"
CYBERCRIME_PORTAL = "https://cybercrime.gov.in"
CHAKSHU_PORTAL = "https://sancharsaathi.gov.in/sfc/"

FAMILY_CHECK_TEXT = (
    "Hi, I just got a call or message that sounded like you, asking for money urgently. "
    "Was that really you? Please call me back on my number."
)
TELL_SOMEONE_TEXT = (
    "I am getting a suspicious call or message asking for money or details. "
    "Please call me now before I do anything."
)


def _whatsapp(text: str) -> str:
    return f"https://wa.me/?text={quote(text)}"


def _call(number: str, label: str) -> ActionButton:
    return ActionButton(label=label, kind="call", href=f"tel:{number}")


# Per scam type: (stop body, say_this, verify title, verify body, verify buttons)
_PLAYBOOK: dict[str, dict] = {
    "police_digital_arrest": {
        "headline": "Stop. Real police never ask for money on a call.",
        "stop": "Hang up now, even if they say you are under arrest or being watched on video.",
        "say": "I will come to the police station in person. Send me a written notice.",
        "verify": (
            "There is no 'digital arrest' in Indian law. Police, CBI, ED, customs and courts never "
            "arrest anyone on a video call and never ask you to transfer money to 'clear your name'. "
            "If you are worried, visit your nearest police station yourself or call 112."
        ),
        "verify_buttons": [_call(EMERGENCY, "Call police (112)")],
    },
    "bank_kyc": {
        "headline": "Stop. Your bank will never ask for your OTP, PIN or password.",
        "stop": "Do not click any link, do not share any code, and end the call or chat.",
        "say": "I will call my bank myself on the number printed on my card.",
        "verify": (
            "Banks never ask for OTP, UPI PIN, CVV or passwords, and never ask you to update KYC "
            "through a link. Call the number on the back of your card, or open your bank's own app "
            "that you already use. Never use a number or link the caller gave you."
        ),
        "verify_buttons": [],
    },
    "courier_parcel": {
        "headline": "Stop. Couriers do not call about illegal parcels or ask for fees by UPI.",
        "stop": "Hang up. Do not pay any 'release fee', 'customs fee' or 'fine'.",
        "say": "I did not send any parcel. I will check with the courier company myself.",
        "verify": (
            "'Drugs found in your parcel' calls are a common start of fake police scams. Check any "
            "parcel only on the courier's official website, typed in yourself, using your own tracking "
            "number. Courier companies never transfer your call to police or CBI."
        ),
        "verify_buttons": [],
    },
    "job_investment": {
        "headline": "Stop. Real jobs never ask you to pay, and real investments never guarantee profit.",
        "stop": "Do not pay any registration fee, task deposit or 'unlock' amount.",
        "say": "I do not pay to get a job or to withdraw my own money.",
        "verify": (
            "Being paid to like videos or rate hotels, then asked to deposit money to 'unlock' your "
            "earnings, is a scam. Promises of fixed high returns are a scam. Check any investment "
            "adviser on SEBI's official website before sending money."
        ),
        "verify_buttons": [ActionButton(label="Check on SEBI website", kind="link", href="https://www.sebi.gov.in/intermediaries.html")],
    },
    "family_impersonation": {
        "headline": "Stop. Check with the real person before you send anything.",
        "stop": "End the call, even if the voice or face looks and sounds exactly right.",
        "say": "I will call you back on your usual number.",
        "verify": (
            "AI can copy a voice from a few seconds of audio, and a video call face can be faked. "
            "Call the person back on the number already saved in your phone, or ask a question only "
            "the real person would know. Do not use the number that called you."
        ),
        "verify_buttons": [ActionButton(label="Ask them on WhatsApp", kind="whatsapp", href=_whatsapp(FAMILY_CHECK_TEXT))],
    },
    "fake_website_ad": {
        "headline": "Stop. Do not enter any details on this page.",
        "stop": "Close the page or ad. Do not enter card details, OTP, login or Aadhaar.",
        "say": "",
        "verify": (
            "Fake shops and fake bank pages copy real logos. Type the official website address "
            "yourself instead of using the link or ad. Very big discounts and countdown timers are "
            "warning signs."
        ),
        "verify_buttons": [],
    },
    "other_scam": {
        "headline": "Stop. This has the signs of a scam.",
        "stop": "Do not send money, codes or documents. End the call or chat.",
        "say": "I will check this myself and get back to you.",
        "verify": (
            "Contact the person or company yourself using a number or website you already trust, "
            "not one they gave you. Real organisations give you time to check."
        ),
        "verify_buttons": [],
    },
}

_SAFE = {
    "headline": "This looks normal, but stay alert.",
    "stop": "No strong scam signs found. If they later ask for money, an OTP, a PIN or secrecy, stop and check again.",
    "say": "",
    "verify": "When in doubt, contact them using a number or website you already trust.",
    "verify_buttons": [],
}

_DAMAGE_FIXES: list[DamageFix] = [
    DamageFix(
        key="paid_money",
        label="I already sent money",
        steps=[
            "Call 1930 now. Reporting within the first hours gives the best chance to freeze the money.",
            "Call your bank on the number on your card and ask them to block the transaction.",
            "Keep screenshots of the chat, the number and the payment reference (UTR).",
            "File a complaint on cybercrime.gov.in.",
        ],
    ),
    DamageFix(
        key="shared_otp",
        label="I shared an OTP",
        steps=[
            "Call your bank now on the number on your card and ask them to block your card or account.",
            "Check your bank app for any payment you did not make.",
        ],
    ),
    DamageFix(
        key="gave_upi_pin",
        label="I gave my UPI PIN",
        steps=[
            "Call your bank now and ask them to block UPI on your account.",
            "Change your UPI PIN in your UPI app once it is safe.",
        ],
    ),
    DamageFix(
        key="installed_app",
        label="I installed an app they asked for",
        steps=[
            "Turn off mobile data and Wi-Fi right now.",
            "Uninstall the app (for example AnyDesk, TeamViewer, or any file they sent).",
            "Do not open banking apps on this phone until someone you trust checks it.",
        ],
    ),
    DamageFix(
        key="entered_password",
        label="I typed a password on their link",
        steps=[
            "Change that password now, using the official app or website.",
            "Turn on two-step verification for that account.",
        ],
    ),
    DamageFix(
        key="shared_documents",
        label="I shared Aadhaar, PAN or photos",
        steps=[
            "Lock your Aadhaar biometrics in the official mAadhaar app or on the UIDAI website.",
            "Watch for loans or SIM cards you did not ask for, and report them.",
        ],
    ),
]


def _stop_step(entry: dict, analysis: Analysis) -> ActionStep:
    body = entry["stop"]
    if "keep_secret" in analysis.asks_for or "stay_on_call" in analysis.asks_for:
        body += " Being told to stay on the line or keep it secret is a trick to stop you from checking."
    return ActionStep(key="stop", title="Stop", body=body, say_this=entry["say"])


def _report_step(analysis: Analysis) -> ActionStep:
    target = "number or message" if analysis.channel in {"call", "sms", "whatsapp"} else "message"
    return ActionStep(
        key="report",
        title="Report it",
        body=(
            f"Report this {target} on Chakshu (Sanchar Saathi) so it can be blocked for others. "
            "If any money has left your account, call 1930 immediately."
        ),
        buttons=[
            ActionButton(label="Report on Chakshu", kind="link", href=CHAKSHU_PORTAL),
            _call(CYBER_HELPLINE, "Call 1930"),
            ActionButton(label="cybercrime.gov.in", kind="link", href=CYBERCRIME_PORTAL),
        ],
    )


def build_plan(analysis: Analysis) -> ActionPlan:
    """Turn an analysis into the five-step plan: Stop, Verify, Protect, Tell, Report."""
    scam_type: ScamType = analysis.scam_type
    if analysis.verdict == "likely_safe" or scam_type == "not_a_scam":
        entry = _SAFE
    else:
        entry = _PLAYBOOK.get(scam_type, _PLAYBOOK["other_scam"])

    steps = [
        _stop_step(entry, analysis),
        ActionStep(key="verify", title="Check the truth", body=entry["verify"], buttons=list(entry["verify_buttons"])),
        ActionStep(
            key="protect",
            title="Protect yourself",
            body="Already shared something or paid? Tap what happened below for exact steps.",
        ),
        ActionStep(
            key="tell",
            title="Tell someone you trust",
            body="Scammers want you alone and rushed. One message to family breaks that.",
            buttons=[ActionButton(label="Message family on WhatsApp", kind="whatsapp", href=_whatsapp(TELL_SOMEONE_TEXT))],
        ),
    ]
    if entry is not _SAFE:
        steps.append(_report_step(analysis))

    return ActionPlan(headline=entry["headline"], steps=steps, already_did=list(_DAMAGE_FIXES))


def plan_strings(plan: ActionPlan) -> list[str]:
    """Every user-visible string in a plan, in a stable order (used for translation)."""
    out = [plan.headline]
    for step in plan.steps:
        out += [step.title, step.body, step.say_this]
        out += [b.label for b in step.buttons]
    for fix in plan.already_did:
        out.append(fix.label)
        out += fix.steps
    return out


WHATSAPP_TEXTS = [FAMILY_CHECK_TEXT, TELL_SOMEONE_TEXT]


def localize_whatsapp(plan: ActionPlan, translated: list[str]) -> ActionPlan:
    """Swap the pre-written WhatsApp messages for their translations (same order as WHATSAPP_TEXTS)."""
    swaps = {_whatsapp(en): _whatsapp(local) for en, local in zip(WHATSAPP_TEXTS, translated) if local}

    def swap(button: ActionButton) -> ActionButton:
        return button.model_copy(update={"href": swaps.get(button.href, button.href)})

    steps = [s.model_copy(update={"buttons": [swap(b) for b in s.buttons]}) for s in plan.steps]
    return plan.model_copy(update={"steps": steps})


def apply_strings(plan: ActionPlan, strings: list[str]) -> ActionPlan:
    """Return a new plan with strings replaced in the same order as plan_strings."""
    it = iter(strings[1:])
    steps = []
    for step in plan.steps:
        title, body, say = next(it), next(it), next(it)
        buttons = [b.model_copy(update={"label": next(it)}) for b in step.buttons]
        steps.append(step.model_copy(update={"title": title, "body": body, "say_this": say, "buttons": buttons}))
    headline_fixes = []
    for fix in plan.already_did:
        label = next(it)
        headline_fixes.append(fix.model_copy(update={"label": label, "steps": [next(it) for _ in fix.steps]}))
    return ActionPlan(headline=strings[0], steps=steps, already_did=headline_fixes)


def narration(plan: ActionPlan) -> str:
    """Short spoken version: the headline plus the first two steps."""
    parts = [plan.headline]
    for step in plan.steps[:2]:
        parts.append(step.body)
        if step.say_this:
            parts.append(step.say_this)
    return " ".join(p for p in parts if p)[:1800]
