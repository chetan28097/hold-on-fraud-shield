// Shows "Check on WhatsApp" buttons only when the WhatsApp bot is configured.
// The link opens WhatsApp with the sandbox join message already typed; the user taps Send.
export async function showWhatsAppLinks() {
  const targets = document.querySelectorAll("[data-whatsapp-link]");
  if (!targets.length) return;
  try {
    const response = await fetch("/api/whatsapp/link");
    if (!response.ok) return;
    const link = await response.json();
    if (!link.available || !link.url.startsWith("https://wa.me/")) return;
    targets.forEach((node) => {
      const anchor = node.matches("a") ? node : node.querySelector("a");
      if (anchor) anchor.href = link.url;
      node.classList.remove("hidden");
    });
  } catch {
    // No bot today: the buttons stay hidden.
  }
}

showWhatsAppLinks();
