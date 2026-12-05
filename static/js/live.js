import { errorMessage, renderResult, speak } from "./render.js";
import { startFeed } from "./feed.js";

const SAMPLES = [
  { sender: "VK-SBIUPD", text: "Dear Customer, your SBI account will be blocked today. Complete KYC now: http://sbi-kyc-update.top/verify" },
  { sender: "9183740265", text: "Your electricity connection will be disconnected tonight at 9:30 PM as last month bill is not updated. Call officer Sanjay 9183740265 immediately." },
  { sender: "AD-INDPST", text: "India Post: your parcel is held at our warehouse due to incomplete address. Pay Rs 25 to reschedule: https://indiapost-redelivery.info" },
  { sender: "VM-HDFCBK", text: "Rs 2,450.00 debited from a/c XX4821 on 05-12 to AMAZON PAY. Not you? Call the number on the back of your card." },
];

const feedBox = document.getElementById("feed");
const detail = document.getElementById("detail");
const errorBox = document.getElementById("error");
const demoButton = document.getElementById("demo-btn");
let sampleIndex = 0;

document.getElementById("webhook-url").textContent = `${location.origin}/api/sms?token=YOUR_TOKEN`;

function open(item) {
  detail.replaceChildren(renderResult(item.result));
  if (window.innerWidth < 960) detail.scrollIntoView({ behavior: "smooth" });
}

startFeed(feedBox, {
  onOpen: open,
  onNew: (item) => {
    open(item);
    if (item.result.analysis.verdict !== "likely_safe") speak(item.result.plan.headline, item.result.language);
  },
});

demoButton.addEventListener("click", async () => {
  errorBox.classList.add("hidden");
  const sample = SAMPLES[sampleIndex++ % SAMPLES.length];
  demoButton.disabled = true;
  demoButton.lastChild.textContent = "Checking...";
  try {
    const response = await fetch("/api/sms/demo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(sample),
    });
    if (!response.ok) throw new Error(await errorMessage(response));
  } catch (err) {
    errorBox.textContent = err.message;
    errorBox.classList.remove("hidden");
  } finally {
    demoButton.disabled = false;
    demoButton.lastChild.textContent = "Send a sample SMS";
  }
});
