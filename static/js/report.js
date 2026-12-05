// Report Kit: after a scam check, fill the complaint, the bank email and the 1930 fact sheet.
// We never submit anything ourselves: the user sends from their own email and portal login.
import { el, errorMessage, icon } from "./render.js";
import { WavRecorder } from "./recorder.js";

const METHODS = [
  ["upi", "UPI (GPay, PhonePe, Paytm)"],
  ["card", "Debit / credit card"],
  ["netbanking", "Net banking"],
  ["wallet", "Wallet"],
  ["other", "Other"],
];
const FIELDS = [
  ["amount", "Amount sent (Rs)", "20000"],
  ["transaction_id", "Transaction ID / UTR", "12-digit number in your bank SMS"],
  ["when", "When", "Today 11:20 am"],
  ["bank", "Your bank", "SBI, HDFC..."],
  ["scammer_account", "Sent to (UPI ID / account)", "name@ybl"],
];

async function copy(text, button) {
  try {
    await navigator.clipboard.writeText(text);
    const label = button.lastChild.textContent;
    button.lastChild.textContent = "Copied";
    setTimeout(() => { button.lastChild.textContent = label; }, 1500);
  } catch {
    window.prompt("Copy this text:", text);
  }
}

function copyButton(text, label = "Copy") {
  const button = el("button", { type: "button", class: "copy" }, icon("ph-copy"), el("span", { text: label }));
  button.addEventListener("click", () => copy(text, button));
  return button;
}

function paymentForm(language) {
  const inputs = {};
  const method = el("select", { id: "kit-method", "aria-label": "How you paid" },
    METHODS.map(([value, label]) => el("option", { value, text: label })));
  const grid = el("div", { class: "kit-grid" },
    FIELDS.map(([key, label, placeholder]) => {
      inputs[key] = el("input", { id: `kit-${key}`, type: "text", placeholder, maxlength: "60", autocomplete: "off" });
      return el("label", { class: "kit-field", for: `kit-${key}` }, el("span", { text: label }), inputs[key]);
    }),
    el("label", { class: "kit-field", for: "kit-method" }, el("span", { text: "How you paid" }), method));

  const status = el("span", { class: "kit-status", "aria-live": "polite" });
  const speakButton = el("button", { type: "button", class: "btn btn-genda" }, icon("ph-microphone"), el("span", { text: "Speak the details" }));
  let recorder = null;

  async function fillFrom(audio) {
    status.textContent = "Reading what you said...";
    const data = new FormData();
    data.append("language", language);
    data.append("audio", audio, "details.wav");
    const response = await fetch("/api/report/details", { method: "POST", body: data });
    if (!response.ok) { status.textContent = await errorMessage(response); return; }
    const { details } = await response.json();
    for (const [key] of FIELDS) if (details[key]) inputs[key].value = details[key];
    if (details.method && details.method !== "none") method.value = details.method;
    status.textContent = "Filled in. Please check the boxes.";
  }

  async function stop() {
    if (!recorder) return;
    const blob = await recorder.stop();
    recorder = null;
    speakButton.classList.remove("recording");
    speakButton.lastChild.textContent = "Speak the details";
    await fillFrom(new File([blob], "details.wav", { type: "audio/wav" }));
  }

  speakButton.addEventListener("click", async () => {
    if (recorder) { await stop(); return; }
    try {
      recorder = new WavRecorder();
      await recorder.start(stop);
      speakButton.classList.add("recording");
      speakButton.lastChild.textContent = "Listening... tap to stop";
      status.textContent = 'Say it like: "I sent 20,000 by PhonePe from SBI, UTR 4123..."';
    } catch {
      recorder = null;
      status.textContent = "Microphone not available. Please type in the boxes.";
    }
  });

  const read = () => ({
    ...Object.fromEntries(FIELDS.map(([key]) => [key, inputs[key].value.trim()])),
    method: method.value,
  });
  const node = el("div", { class: "kit-form" },
    el("div", { class: "kit-speak" }, speakButton, status),
    grid);
  return { node, read };
}

function renderKit(kit) {
  const blocks = [];
  if (kit.bank_email) {
    blocks.push(el("div", { class: "kit-block" },
      el("div", { class: "kit-block-head" }, el("span", { class: "n", text: "1" }), el("h4", { text: "Email your bank now" })),
      el("p", { class: "muted", text: "Asks them to block your account and stop the money. Opens in your own email: add your bank's complaint email and press send." }),
      el("div", { class: "step-actions" },
        el("a", { class: "btn btn-primary", href: kit.bank_email.href }, icon("ph-envelope-simple"), "Open email to bank"),
        copyButton(`${kit.bank_email.subject}\n\n${kit.bank_email.body}`, "Copy email"))));
  }
  const n = kit.bank_email ? 2 : 1;
  blocks.push(el("div", { class: "kit-block" },
    el("div", { class: "kit-block-head" }, el("span", { class: "n", text: String(n) }), el("h4", { text: "File the complaint on cybercrime.gov.in" })),
    el("p", { class: "muted", text: "Log in with your mobile OTP, then copy each box into the form. Fill anything in [brackets]." }),
    el("dl", { class: "kit-fields" }, kit.portal_fields.map((f) => el("div", { class: "kit-row" },
      el("dt", { text: f.label }),
      el("dd", {}, el("span", { text: f.value }), copyButton(f.value))))),
    el("div", { class: "step-actions" },
      el("a", { class: "btn btn-ghost", href: kit.portal_url, target: "_blank", rel: "noopener" }, icon("ph-arrow-square-out"), "Open cybercrime.gov.in"))));

  const shareButton = navigator.share
    ? el("button", { type: "button", class: "btn btn-ghost", onclick: () => navigator.share({ title: "Scam report", text: kit.evidence }).catch(() => {}) }, icon("ph-share-network"), "Share")
    : null;
  blocks.push(el("div", { class: "kit-block" },
    el("div", { class: "kit-block-head" }, el("span", { class: "n", text: String(n + 1) }), el("h4", { text: "Call 1930 and read this out" })),
    el("pre", { class: "kit-evidence", text: kit.evidence }),
    el("div", { class: "step-actions" },
      el("a", { class: "btn btn-primary", href: "tel:1930" }, icon("ph-phone"), "Call 1930"),
      copyButton(kit.evidence, "Copy all"),
      shareButton)));
  return el("div", { class: "kit-output" }, blocks);
}

export function renderReportKit(result, message) {
  const output = el("div");
  const error = el("div", { class: "error hidden", role: "alert" });
  const form = paymentForm(result.language);
  form.node.classList.add("hidden");
  let paid = false;

  const choice = el("div", { class: "kit-choice", role: "group", "aria-label": "Did you send money?" });
  const options = [["no", "No, I didn't pay"], ["yes", "Yes, I sent money"]].map(([value, label]) => {
    const button = el("button", { type: "button", class: "choice", "aria-pressed": value === "no" ? "true" : "false", text: label });
    button.addEventListener("click", () => {
      paid = value === "yes";
      options.forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
      form.node.classList.toggle("hidden", !paid);
      output.replaceChildren();
    });
    return button;
  });
  choice.append(...options);

  const make = el("button", { type: "button", class: "btn btn-ink btn-block" }, icon("ph-file-text"), "Make my report");
  make.addEventListener("click", async () => {
    error.classList.add("hidden");
    make.disabled = true;
    try {
      const details = paid ? form.read() : { method: "none" };
      if (paid && details.method === "none") details.method = "other";
      const response = await fetch("/api/report", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ analysis: result.analysis, message: message.slice(0, 6000), details }),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      output.replaceChildren(renderKit(await response.json()));
      output.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      error.textContent = err.message;
      error.classList.remove("hidden");
    } finally {
      make.disabled = false;
    }
  });

  return el("section", { class: "kit", "aria-label": "Report Kit" },
    el("div", { class: "kit-head" },
      el("span", { class: "kit-tag" }, icon("ph-lightning", true), "Report Kit"),
      el("h3", { text: "We'll fill the complaint for you" }),
      el("p", { class: "muted", text: "Bank email, cybercrime complaint and the facts for your 1930 call. You just check and send." })),
    el("p", { class: "kit-q", text: "Did you send any money?" }),
    choice, form.node, make, error, output);
}
