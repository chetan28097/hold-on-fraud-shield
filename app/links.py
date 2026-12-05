"""Deterministic link inspection: no AI, so the reasons are exact and explainable."""

from __future__ import annotations

import ipaddress
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

URL_PATTERN = re.compile(
    r"(?:https?://[^\s<>\"')]+)|(?:\b(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|co\.in|top|xyz|info|click|live|shop|buzz|icu|online|site|link|vip|cc|me|net|org)(?:/[^\s<>\"')]*)?)",
    re.IGNORECASE,
)

# Brand keyword -> official registrable domains
OFFICIAL_DOMAINS: dict[str, set[str]] = {
    "sbi": {"sbi.co.in", "onlinesbi.sbi", "sbi.bank.in", "onlinesbi.com", "sbicard.com", "sbi"},
    "hdfc": {"hdfcbank.com", "hdfc.bank.in", "hdfcbank.bank.in"},
    "icici": {"icicibank.com", "icici.bank.in"},
    "axis": {"axisbank.com", "axis.bank.in"},
    "kotak": {"kotak.com", "kotak.bank.in"},
    "paytm": {"paytm.com", "paytmbank.com"},
    "phonepe": {"phonepe.com"},
    "amazon": {"amazon.in", "amazon.com"},
    "flipkart": {"flipkart.com"},
    "indiapost": {"indiapost.gov.in"},
    "fedex": {"fedex.com"},
    "dhl": {"dhl.com", "dhl.co.in"},
    "bluedart": {"bluedart.com"},
    "uidai": {"uidai.gov.in"},
    "aadhaar": {"uidai.gov.in"},
    "incometax": {"incometax.gov.in"},
    "npci": {"npci.org.in"},
    "irctc": {"irctc.co.in"},
    "bescom": {"bescom.co.in", "bescom.karnataka.gov.in"},
    "kyc": set(),
}
SHORTENERS = {"bit.ly", "tinyurl.com", "cutt.ly", "rb.gy", "t.ly", "is.gd", "shorturl.at", "tiny.cc", "s.id", "goo.su"}
RISKY_TLDS = {"top", "xyz", "info", "click", "live", "shop", "buzz", "icu", "online", "site", "link", "vip", "cc", "rest", "cfd", "sbs"}
TWO_PART_SUFFIXES = {"co.in", "gov.in", "org.in", "net.in", "ac.in", "bank.in", "co.uk"}

Risk = Literal["danger", "caution", "ok"]


class LinkCheck(BaseModel):
    url: str
    domain: str
    risk: Risk
    reasons: list[str]


def registrable_domain(host: str) -> str:
    parts = host.lower().strip(".").split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_PART_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _host(url: str) -> str:
    candidate = url if re.match(r"^https?://", url, re.I) else f"http://{url}"
    try:
        return (urlsplit(candidate).hostname or "").lower()
    except ValueError:
        return ""


def inspect(url: str) -> LinkCheck | None:
    host = _host(url)
    if not host or "." not in host:
        return None
    domain = registrable_domain(host)
    reasons: list[str] = []
    danger = False

    try:
        ipaddress.ip_address(host)
        reasons.append("The link is a bare number address, not a real website name.")
        danger = True
    except ValueError:
        pass

    if "xn--" in host:
        reasons.append("Uses look-alike letters from another alphabet to copy a real name.")
        danger = True

    for brand, official in OFFICIAL_DOMAINS.items():
        if brand in host.replace("-", "").replace(".", "") and domain not in official:
            if official:
                reasons.append(f"Mentions '{brand.upper()}' but is not {brand.upper()}'s official website.")
            else:
                reasons.append("Asks you to update KYC through a link. Real KYC updates never happen this way.")
            danger = True
            break

    if domain in SHORTENERS:
        reasons.append("A short link hides where it really goes.")
    tld = host.rsplit(".", 1)[-1]
    if tld in RISKY_TLDS:
        reasons.append(f"Ends in '.{tld}', which scam sites use often and real banks never use.")
        danger = danger or any("official" in r for r in reasons)
    if url.lower().startswith("http://"):
        reasons.append("Not a secure (https) link.")

    risk: Risk = "danger" if danger else ("caution" if reasons else "ok")
    return LinkCheck(url=url[:300], domain=domain, risk=risk, reasons=reasons)


def find_links(text: str, extra: list[str] | None = None) -> list[str]:
    seen: list[str] = []
    for url in [*URL_PATTERN.findall(text or ""), *(extra or [])]:
        cleaned = url.rstrip(".,;:!?")
        if cleaned and cleaned.lower() not in {s.lower() for s in seen}:
            seen.append(cleaned)
    return seen[:8]


def inspect_all(text: str, extra: list[str] | None = None) -> list[LinkCheck]:
    return [c for c in (inspect(u) for u in find_links(text, extra)) if c is not None]
