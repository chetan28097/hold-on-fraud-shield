// Shared rendering for results and the SMS feed items. All user and AI text goes through textContent.

const STEP_ICONS = {
  stop: "ph-phone-x",
  verify: "ph-magnifying-glass",
  protect: "ph-lock-key",
  tell: "ph-users-three",
  report: "ph-megaphone",
};
const VERDICT_ICONS = { scam: "ph-warning-octagon", suspicious: "ph-warning", likely_safe: "ph-check-circle" };
const VERDICT_LABELS = { scam: "Scam", suspicious: "Suspicious", likely_safe: "Looks normal" };
const SCAM_LABELS = {
  police_digital_arrest: "fake police",
  bank_kyc: "fake bank or KYC",
  courier_parcel: "fake courier",
  job_investment: "fake job or investment",
  family_impersonation: "pretending to be family",
  fake_website_ad: "fake website or ad",
  other_scam: "warning signs",
};
const BUTTON_ICONS = { call: "ph-phone", link: "ph-arrow-square-out", whatsapp: "ph-whatsapp-logo" };
const TACTIC_LABELS = {
  authority: "Pretends to be in charge",
  urgency: "Rushes you",
  fear_or_threat: "Scares you",
  secrecy: "Asks you to keep it secret",
  isolation: "Keeps you on the line",
  too_good_to_be_true: "Too good to be true",
  emotional_pressure: "Plays on your feelings",
  impersonation: "Pretends to be someone you trust",
  suspicious_link: "Suspicious link",
  payment_request: "Asks for money",
};

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === "") continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export const icon = (name, fill = false) => el("i", { class: `${fill ? "ph-fill" : "ph-bold"} ${name}`, "aria-hidden": "true" });

let currentAudio = null;

export async function speak(text, language, button) {
  if (!text) return;
  if (currentAudio) { currentAudio.pause(); currentAudio = null; }
  window.speechSynthesis?.cancel();
  const original = button ? button.innerHTML : "";
  if (button) { button.disabled = true; button.textContent = "Preparing voice..."; }
  try {
    const response = await fetch("/api/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: text.slice(0, 2000), language }),
    });
    if (response.status === 200) {
      const url = URL.createObjectURL(await response.blob());
      currentAudio = new Audio(url);
      currentAudio.addEventListener("ended", () => URL.revokeObjectURL(url));
      await currentAudio.play();
      return;
    }
    browserSpeak(text, language);
  } catch {
    browserSpeak(text, language);
  } finally {
    if (button) { button.disabled = false; button.innerHTML = original; }
  }
}

function browserSpeak(text, language) {
  if (!("speechSynthesis" in window)) return;
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = language;
  utterance.rate = 0.92;
  window.speechSynthesis.speak(utterance);
}

function renderButtons(buttons) {
  if (!buttons?.length) return null;
  return el("div", { class: "step-actions" },
    buttons.map((b, i) => el("a", {
      class: b.kind === "call" || (i === 0 && b.kind === "whatsapp") ? "btn btn-primary" : "btn btn-ghost",
      href: b.href,
      target: b.kind === "call" ? undefined : "_blank",
      rel: b.kind === "call" ? undefined : "noopener",
    }, icon(BUTTON_ICONS[b.kind] || "ph-arrow-right"), b.label)));
}

function renderDamage(fixes) {
  const output = el("div");
  const options = el("div", { class: "damage-options", role: "group", "aria-label": "What has already happened" });
  for (const fix of fixes) {
    const button = el("button", { type: "button", "aria-pressed": "false", text: fix.label });
    button.addEventListener("click", () => {
      const pressed = button.getAttribute("aria-pressed") === "true";
      options.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false"));
      output.replaceChildren();
      if (pressed) return;
      button.setAttribute("aria-pressed", "true");
      output.append(el("ol", { class: "damage-steps" }, fix.steps.map((s) => el("li", { text: s }))));
    });
    options.append(button);
  }
  return el("div", { class: "damage" }, options, output);
}

function renderStep(step) {
  const children = [
    el("div", { class: "step-title", text: step.title }),
    el("p", { class: "step-body", text: step.body }),
  ];
  if (step.say_this) children.push(el("div", { class: "say" }, el("small", { text: "Say this" }), step.say_this));
  const buttons = renderButtons(step.buttons);
  if (buttons) children.push(buttons);
  return el("li", { class: "step" },
    el("span", { class: "step-icon" }, icon(STEP_ICONS[step.key] || "ph-check")),
    el("div", {}, children));
}

function renderLinks(links) {
  const flagged = (links || []).filter((l) => l.risk !== "ok");
  if (!flagged.length) return null;
  return el("div", { class: "links" },
    flagged.map((l) => el("div", { class: `link-row ${l.risk}` },
      el("strong", { text: l.risk === "danger" ? "Do not open this link" : "Be careful with this link" }),
      el("code", { text: l.domain }),
      el("span", { class: "muted", text: l.reasons.join(" ") }))));
}

function fold(title, ...body) {
  return el("details", { class: "more" }, el("summary", { text: title }), el("div", { class: "more-body" }, body));
}

export function renderResult(result, { autoSpeak = false } = {}) {
  const { analysis, plan } = result;
  const verdict = analysis.verdict;
  const meta = analysis.claimed_identity ? `Pretending to be: ${analysis.claimed_identity}` : analysis.summary;
  const kicker = verdict === "likely_safe" ? VERDICT_LABELS[verdict] : `${VERDICT_LABELS[verdict]}: ${SCAM_LABELS[analysis.scam_type] || "warning signs"}`;
  const card = el("article", { class: "plan-card", "aria-live": "polite" },
    el("div", { class: `verdict ${verdict}` },
      icon(VERDICT_ICONS[verdict], true),
      el("div", {},
        el("span", { class: "verdict-kicker", text: kicker }),
        el("div", { class: "verdict-title", text: plan.headline }),
        el("div", { class: "verdict-meta", text: meta }))));

  const speakButton = el("button", { class: "btn btn-ink", type: "button" }, icon("ph-speaker-high"), "Read aloud");
  speakButton.addEventListener("click", () => speak(result.narration, result.language, speakButton));
  card.append(el("div", { class: "speak-bar" }, speakButton, el("span", { class: "help", text: analysis.summary })));

  const links = renderLinks(result.links);
  if (links) card.append(links);

  const protect = plan.steps.find((s) => s.key === "protect");
  card.append(el("ol", { class: "steps" }, plan.steps.filter((s) => s.key !== "protect").map(renderStep)));

  if (protect) card.append(fold("Already shared an OTP or paid?", renderDamage(plan.already_did)));
  if (analysis.tactics?.length) {
    card.append(fold("Why we think so",
      el("ul", { class: "evidence-list" }, analysis.tactics.map((t) => el("li", {},
        el("q", { text: t.quote }),
        el("span", { text: `${TACTIC_LABELS[t.name] || t.name}. ${t.explanation}` }))))));
  }
  if (result.transcript) {
    card.append(fold("What we heard", el("p", { class: "muted", text: `"${result.transcript}"${result.speech_provider === "gnani" ? " (transcribed by Gnani)" : ""}` })));
  }
  if (autoSpeak) setTimeout(() => speak(result.narration, result.language, speakButton), 300);
  return card;
}

export function timeAgo(seconds) {
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  return `${Math.floor(diff / 3600)} h ago`;
}

export function renderFeedItem(item, onOpen, fresh = false) {
  const verdict = item.result.analysis.verdict;
  return el("button", { class: `feed-item${fresh ? " fresh" : ""}`, type: "button", onclick: () => onOpen(item) },
    el("span", { class: `badge ${verdict}`, text: VERDICT_LABELS[verdict] }),
    el("span", { style: "min-width:0" },
      el("div", { class: "msg", text: item.text }),
      el("div", { class: "from", text: `From ${item.sender}${item.source === "demo" ? " (sample)" : ""}` })),
    el("time", { text: timeAgo(item.received_at) }));
}

export async function errorMessage(response) {
  try {
    const data = await response.json();
    if (typeof data.detail === "string") return data.detail;
  } catch { /* fall through */ }
  return "Something went wrong. If someone is asking for money or an OTP, do not send it. Call 1930 for help.";
}
