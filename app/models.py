"""Data shapes shared by the analyzer, the action planner and the API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.links import LinkCheck

ScamType = Literal[
    "police_digital_arrest",
    "bank_kyc",
    "courier_parcel",
    "job_investment",
    "family_impersonation",
    "fake_website_ad",
    "other_scam",
    "not_a_scam",
]

Verdict = Literal["scam", "suspicious", "likely_safe"]

Channel = Literal["call", "sms", "whatsapp", "email", "video_call", "website_or_ad", "unknown"]

Ask = Literal[
    "money_transfer",
    "otp",
    "upi_pin",
    "password",
    "card_details",
    "install_app",
    "personal_documents",
    "click_link",
    "keep_secret",
    "stay_on_call",
]

TacticName = Literal[
    "authority",
    "urgency",
    "fear_or_threat",
    "secrecy",
    "isolation",
    "too_good_to_be_true",
    "emotional_pressure",
    "impersonation",
    "suspicious_link",
    "payment_request",
]


class Tactic(BaseModel):
    name: TacticName
    quote: str = Field(description="Exact short quote from the message that shows this tactic.")
    explanation: str = Field(description="One plain sentence a non-technical person understands.")


class Analysis(BaseModel):
    """What Gemini extracts from the user's message. Facts only, no advice."""

    verdict: Verdict
    scam_type: ScamType
    claimed_identity: str = Field(description="Who the sender claims to be, e.g. 'CBI officer', 'your son', 'SBI bank'. Empty if none.")
    channel: Channel
    asks_for: list[Ask] = Field(default_factory=list)
    tactics: list[Tactic] = Field(default_factory=list)
    summary: str = Field(description="One plain-English sentence describing what is happening.")
    extracted_text: str = Field(default="", description="Text read from a screenshot, if an image was given.")
    links: list[str] = Field(default_factory=list)
    phone_numbers: list[str] = Field(default_factory=list)


ActionKind = Literal["call", "link", "whatsapp"]


class ActionButton(BaseModel):
    label: str
    kind: ActionKind
    href: str


class ActionStep(BaseModel):
    key: Literal["stop", "verify", "protect", "tell", "report"]
    title: str
    body: str
    say_this: str = ""
    buttons: list[ActionButton] = Field(default_factory=list)


class DamageFix(BaseModel):
    key: str
    label: str
    steps: list[str]


class ActionPlan(BaseModel):
    headline: str
    steps: list[ActionStep]
    already_did: list[DamageFix]


class CheckResult(BaseModel):
    analysis: Analysis
    plan: ActionPlan
    language: str
    transcript: str = ""
    speech_provider: str = ""
    narration: str = ""
    links: list[LinkCheck] = Field(default_factory=list)
