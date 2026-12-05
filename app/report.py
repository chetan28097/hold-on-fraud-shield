"""Report Kit: turn a check into ready-to-use complaint text.

We cannot submit the cybercrime portal or Chakshu for the user (both need the victim's own
OTP and a CAPTCHA), and banks act on mail from the customer's registered address. So we do
everything up to the final tap: fields in the portal's order, a written bank email opened in
the user's own mail app, and one evidence page to read out on the 1930 call.
Complaint text stays in English, which is what the portal, banks and police work in.
"""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from app.config import MAX_TEXT_CHARS
from app.models import Analysis, Channel

PORTAL_URL = "https://cybercrime.gov.in/"
HELPLINE = "1930"
RBI_LIABILITY_CIRCULAR = "RBI circular DBR.No.Leg.BC.78/09.07.005/2017-18 dated 6 July 2017"
PORTAL_MIN_DESCRIPTION = 200
MESSAGE_QUOTE_CHARS = 600

PayMethod = Literal["upi", "card", "netbanking", "wallet", "other", "none"]

SUB_CATEGORY_BY_METHOD = {
    "upi": "UPI Related Frauds",
    "card": "Debit/Credit Card Fraud/Sim Swap Fraud",
    "netbanking": "Internet Banking Related Fraud",
    "wallet": "E-Wallet Related Fraud",
}
NO_PAYMENT_SUB_CATEGORY = "Fraud Call/Vishing"
METHOD_LABELS = {"upi": "UPI", "card": "debit/credit card", "netbanking": "net banking", "wallet": "e-wallet", "other": "bank transfer"}
CHANNEL_LABELS: dict[Channel, str] = {
    "call": "a phone call",
    "sms": "an SMS",
    "whatsapp": "a WhatsApp message",
    "email": "an email",
    "video_call": "a video call",
    "website_or_ad": "a website or online ad",
    "unknown": "a message",
}


class PaymentDetails(BaseModel):
    """What the user tells us about money already sent. Every field is optional."""

    amount: str = Field(default="", max_length=40, description="Amount lost in rupees, digits only if possible.")
    transaction_id: str = Field(default="", max_length=60, description="UTR, UPI reference or transaction ID.")
    when: str = Field(default="", max_length=60, description="Date and time of the payment or call.")
    bank: str = Field(default="", max_length=80, description="The user's bank or wallet the money left from.")
    method: PayMethod = Field(default="none", description="How the money was sent; 'none' if nothing was paid.")
    scammer_account: str = Field(default="", max_length=120, description="UPI ID, account number or wallet the money went to.")


class ReportRequest(BaseModel):
    analysis: Analysis
    message: str = Field(default="", max_length=MAX_TEXT_CHARS)
    details: PaymentDetails = Field(default_factory=PaymentDetails)


class ReportField(BaseModel):
    label: str
    value: str


class EmailDraft(BaseModel):
    subject: str
    body: str
    href: str


class ReportKit(BaseModel):
    lost_money: bool
    portal_url: str = PORTAL_URL
    portal_fields: list[ReportField]
    bank_email: EmailDraft | None
    evidence: str


def _or(value: str, placeholder: str) -> str:
    return value.strip() or f"[{placeholder}]"


def _lost_money(details: PaymentDetails) -> bool:
    return bool(details.amount.strip()) or details.method != "none"


def _who(analysis: Analysis) -> str:
    return analysis.claimed_identity.strip() or "someone I do not know"


def _description(request: ReportRequest, lost: bool) -> str:
    analysis, details = request.analysis, request.details
    when = details.when.strip() or "[date and time]"
    numbers = ", ".join(analysis.phone_numbers) or "an unknown number"
    parts = [
        f"On {when}, I received {CHANNEL_LABELS[analysis.channel]} from {numbers} from a person claiming to be {_who(analysis)}.",
        analysis.summary.strip(),
    ]
    if analysis.links:
        parts.append(f"They sent these links: {', '.join(analysis.links)}.")
    if lost:
        method = METHOD_LABELS.get(details.method, "bank transfer")
        parts.append(
            f"I was pressured into sending Rs {_or(details.amount, 'amount')} by {method} from my "
            f"{_or(details.bank, 'bank')} account to {_or(details.scammer_account, 'their UPI ID or account')} "
            f"(transaction ID {_or(details.transaction_id, 'UTR number')})."
        )
    message = request.message.strip()
    if message:
        parts.append(f'What they said or sent: "{message[:MESSAGE_QUOTE_CHARS]}"')
    parts.append(
        "I request action against the suspect, blocking of the number and links, and help to freeze and recover my money."
        if lost else "I am reporting this so the number and links can be blocked before others are cheated."
    )
    text = " ".join(p for p in parts if p)
    if len(text) < PORTAL_MIN_DESCRIPTION:
        text += " I did not share any further details with them and I am ready to give more information if needed."
    return text


def _portal_fields(request: ReportRequest, lost: bool) -> list[ReportField]:
    analysis, details = request.analysis, request.details
    sub_category = SUB_CATEGORY_BY_METHOD.get(details.method, NO_PAYMENT_SUB_CATEGORY) if lost else NO_PAYMENT_SUB_CATEGORY
    fields = [
        ReportField(label="Category", value="Online Financial Fraud"),
        ReportField(label="Sub-category", value=sub_category),
        ReportField(label="Date and time of incident", value=_or(details.when, "Date and time it happened")),
        ReportField(label="How it happened", value=CHANNEL_LABELS[analysis.channel].split(" ", 1)[1].capitalize()),
        ReportField(label="Suspect claimed to be", value=_who(analysis)),
        ReportField(label="Suspect mobile number", value=", ".join(analysis.phone_numbers) or "[Not known]"),
        ReportField(label="Suspect website / link", value=", ".join(analysis.links) or "[None]"),
    ]
    if lost:
        fields += [
            ReportField(label="Money sent to (UPI ID / account)", value=_or(details.scammer_account, "UPI ID or account number")),
            ReportField(label="Your bank / wallet", value=_or(details.bank, "Your bank")),
            ReportField(label="Transaction ID / UTR", value=_or(details.transaction_id, "12-digit UTR from your bank SMS")),
            ReportField(label="Fraud amount (Rs)", value=_or(details.amount, "Amount")),
        ]
    fields.append(ReportField(label="Incident description", value=_description(request, lost)))
    return fields


def _bank_email(request: ReportRequest) -> EmailDraft:
    details = request.details
    txn = _or(details.transaction_id, "transaction ID")
    subject = f"URGENT: Fraudulent transaction, please block and raise dispute (Txn {txn})"
    body = "\n".join([
        "Dear Sir/Madam,",
        "",
        f"I am a customer of {_or(details.bank, 'your bank')}. I have been cheated by a scammer and need urgent help.",
        "",
        f"Amount: Rs {_or(details.amount, 'amount')}",
        f"Date and time: {_or(details.when, 'date and time')}",
        f"Transaction ID / UTR: {txn}",
        f"Sent to: {_or(details.scammer_account, 'UPI ID or account number')}",
        f"Payment method: {METHOD_LABELS.get(details.method, 'bank transfer')}",
        "My account / card (last 4 digits): [XXXX]",
        "",
        "Please immediately:",
        "1. Block my card / UPI / net banking to stop any further debits.",
        "2. Raise a dispute and request the beneficiary bank to freeze the money.",
        "3. Share the complaint reference number with me.",
        "",
        f"I have reported this to the National Cyber Crime Helpline {HELPLINE} (acknowledgement no: [number]).",
        f"I am reporting this promptly, as required under the {RBI_LIABILITY_CIRCULAR} on limiting customer liability.",
        "",
        "Regards,",
        "[Your name]",
        "[Registered mobile number]",
    ])
    href = f"mailto:?subject={quote(subject)}&body={quote(body)}"
    return EmailDraft(subject=subject, body=body, href=href)


def _evidence(request: ReportRequest, fields: list[ReportField], lost: bool) -> str:
    lines = ["SCAM REPORT: KEY FACTS", f"Call {HELPLINE} (National Cyber Crime Helpline) and read these out.", ""]
    lines += [f"{f.label}: {f.value}" for f in fields if f.label != "Incident description"]
    if request.analysis.tactics:
        lines += ["", "What they said:"]
        lines += [f'- "{t.quote}"' for t in request.analysis.tactics]
    lines += ["", "What happened:", next(f.value for f in fields if f.label == "Incident description")]
    if lost:
        lines += ["", "Also: call your bank's fraud helpline (number on your card) and ask them to block and dispute."]
    return "\n".join(lines)


def build_kit(request: ReportRequest) -> ReportKit:
    lost = _lost_money(request.details)
    fields = _portal_fields(request, lost)
    return ReportKit(
        lost_money=lost,
        portal_fields=fields,
        bank_email=_bank_email(request) if lost else None,
        evidence=_evidence(request, fields, lost),
    )
