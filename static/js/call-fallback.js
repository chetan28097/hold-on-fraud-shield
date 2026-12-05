// On a laptop a tel: link often does nothing. There, show the number to dial from a phone,
// plus the online reporting option, instead of a dead button. Phones keep the native dialer.

const DESKTOP = window.matchMedia("(hover: hover) and (pointer: fine)");
const PORTAL = "https://cybercrime.gov.in/";

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

function buildDialog(number, href) {
  const copy = el("button", { type: "button", class: "btn btn-ink" }, "Copy number");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(number);
      copy.textContent = "Copied";
    } catch {
      copy.textContent = number;
    }
  });
  const close = el("button", { type: "button", class: "btn btn-ghost", value: "close" }, "Close");
  const dialog = el("dialog", { class: "call-dialog", "aria-labelledby": "call-dialog-title" },
    el("p", { class: "call-kicker" }, "Call from your phone"),
    el("p", { class: "call-number", id: "call-dialog-title" }, number),
    el("p", {}, number === "1930"
      ? "National Cyber Crime Helpline, 24×7. Call within the first hour: the bank can still freeze the money."
      : "Dial this number from your mobile phone now."),
    el("div", { class: "call-actions" },
      copy,
      el("a", { class: "btn btn-ghost", href }, "Open calling app"),
      el("a", { class: "btn btn-ghost", href: PORTAL, target: "_blank", rel: "noopener" }, "Report online"),
      close),
  );
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  return dialog;
}

document.addEventListener("click", (event) => {
  const link = event.target.closest?.('a[href^="tel:"]');
  if (!link || !DESKTOP.matches || link.closest(".call-dialog")) return;
  event.preventDefault();
  const href = link.getAttribute("href");
  const dialog = buildDialog(href.slice("tel:".length), href);
  document.body.append(dialog);
  dialog.showModal();
});
