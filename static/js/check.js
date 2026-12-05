import { el, errorMessage, renderResult } from "./render.js";
import { WavRecorder } from "./recorder.js";
import { renderReportKit } from "./report.js";

const EXAMPLES = {
  police: "Caller says: This is Inspector Rakesh Verma from CBI Mumbai. A parcel in your name had drugs and fake passports. You are under digital arrest. Stay on this video call and do not tell anyone in your family. To clear your name, transfer 85,000 rupees to the RBI verification account within one hour.",
  bank: "Dear Customer, your SBI YONO account will be BLOCKED today due to pending KYC. Update PAN immediately: http://sbi-kyc-verify.top/update Call 7029384156 for help.",
  family: "Voice note on WhatsApp from new number: Papa it's me Rohan, I had an accident, my phone broke. Please send 40,000 on this UPI right now for the hospital. Don't tell mummy, she will panic. Please hurry.",
  job: "Hello! I am Priya from Amazon HR. Earn 3,000 to 8,000 daily from home by liking YouTube videos. First task is free, then deposit 2,000 to unlock higher paying tasks. Limited seats, reply YES now.",
  courier: "FedEx: Your parcel to Taiwan was stopped by customs. It contains 5 passports and MDMA. Press 1 to talk to the customer care officer. Your call will be transferred to Mumbai Cyber Police.",
};

const form = document.getElementById("check-form");
const textInput = document.getElementById("text");
const languageBox = document.getElementById("languages");
const recordHelp = document.getElementById("record-help");
const RECORD_HELP = recordHelp.textContent;
const currentLanguage = () => languageBox.querySelector("input:checked")?.value || "en-IN";
const audioInput = document.getElementById("audio-file");
const imageInput = document.getElementById("image-file");
const recordButton = document.getElementById("record-btn");
const attached = document.getElementById("attached");
const errorBox = document.getElementById("error");
const submit = document.getElementById("submit");
const resultBox = document.getElementById("result");
const autoSpeak = document.getElementById("auto-speak");
autoSpeak.checked = localStorage.getItem("holdon-autospeak") !== "off";
autoSpeak.addEventListener("change", () => localStorage.setItem("holdon-autospeak", autoSpeak.checked ? "on" : "off"));

const state = { audio: null, audioName: "", image: null };
let recorder = null;

const savedLanguage = localStorage.getItem("holdon-language");
const savedRadio = savedLanguage && languageBox.querySelector(`input[value="${savedLanguage}"]`);
if (savedRadio) savedRadio.checked = true;
languageBox.addEventListener("change", () => localStorage.setItem("holdon-language", currentLanguage()));

function showError(message) {
  errorBox.textContent = message;
  errorBox.classList.toggle("hidden", !message);
}

function renderAttached() {
  const chips = [];
  if (state.audio) chips.push(chip(`Recording: ${state.audioName}`, () => { state.audio = null; audioInput.value = ""; }));
  if (state.image) chips.push(chip(`Screenshot: ${state.image.name}`, () => { state.image = null; imageInput.value = ""; }));
  attached.replaceChildren(...chips);
}

function chip(label, onRemove) {
  return el("span", { class: "chip" }, label,
    el("button", { type: "button", "aria-label": `Remove ${label}`, onclick: () => { onRemove(); renderAttached(); } },
      el("i", { class: "ph-bold ph-x", "aria-hidden": "true" })));
}

audioInput.addEventListener("change", () => {
  const file = audioInput.files[0];
  if (!file) return;
  state.audio = file;
  state.audioName = file.name;
  renderAttached();
});

imageInput.addEventListener("change", () => {
  state.image = imageInput.files[0] || null;
  renderAttached();
});

async function stopRecording() {
  if (!recorder) return;
  const blob = await recorder.stop();
  recorder = null;
  state.audio = new File([blob], "recording.wav", { type: "audio/wav" });
  state.audioName = `${Math.round(blob.size / 32000)} seconds`;
  recordButton.classList.remove("recording");
  recordButton.querySelector(".tile-title").textContent = "Speak";
  recordHelp.textContent = RECORD_HELP;
  renderAttached();
}

recordButton.addEventListener("click", async () => {
  showError("");
  if (recorder) { await stopRecording(); return; }
  try {
    recorder = new WavRecorder();
    await recorder.start(stopRecording);
    recordButton.classList.add("recording");
    recordButton.querySelector(".tile-title").textContent = "Listening... tap to stop";
    recordHelp.textContent = "Up to 30 seconds. Speak close to the phone.";
  } catch {
    recorder = null;
    showError("We could not use the microphone. Allow microphone access, or type what they said.");
  }
});

document.getElementById("examples").addEventListener("click", (event) => {
  const key = event.target.dataset?.example;
  if (!key) return;
  textInput.value = EXAMPLES[key];
  textInput.focus();
});

const STAGES = [
  "Listening to the recording",
  "Reading who they claim to be",
  "Spotting the pressure tricks",
  "Preparing your steps",
  "Translating into your language",
];
let stageTimer = null;

function showLoading() {
  const stage = el("span", { class: "skeleton-stage", text: STAGES[state.audio ? 0 : 1] });
  resultBox.replaceChildren(el("div", { class: "skeleton", "aria-busy": "true" },
    el("div", { class: "skeleton-head" }),
    el("div", { class: "skeleton-line" }), el("div", { class: "skeleton-line short" }), el("div", { class: "skeleton-line" }),
    el("p", { class: "skeleton-note" }, "Do not pay or share any code while we check.", stage)));
  let index = state.audio ? 0 : 1;
  const last = currentLanguage() === "en-IN" ? STAGES.length - 2 : STAGES.length - 1;
  clearInterval(stageTimer);
  stageTimer = setInterval(() => {
    index = Math.min(index + 1, last);
    stage.textContent = STAGES[index];
  }, 3500);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showError("");
  if (recorder) await stopRecording();
  const text = textInput.value.trim();
  if (!text && !state.audio && !state.image) {
    showError("Paste the message, record what they said, or add a screenshot.");
    return;
  }
  const data = new FormData();
  data.append("text", text);
  data.append("language", currentLanguage());
  if (state.audio) data.append("audio", state.audio, state.audio.name);
  if (state.image) data.append("image", state.image, state.image.name);

  submit.disabled = true;
  showLoading();
  resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
  try {
    const response = await fetch("/api/check", { method: "POST", body: data });
    if (!response.ok) throw new Error(await errorMessage(response));
    const result = await response.json();
    const card = renderResult(result, { autoSpeak: autoSpeak.checked });
    if (result.analysis.verdict !== "likely_safe") {
      const message = [text, result.transcript].filter(Boolean).join("\n");
      card.insertBefore(renderReportKit(result, message), card.querySelector("details.more"));
    }
    resultBox.replaceChildren(card);
    resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    resultBox.replaceChildren();
    showError(err.message || "Something went wrong. Please try again.");
  } finally {
    clearInterval(stageTimer);
    submit.disabled = false;
  }
});
