// Polls the live SMS feed and keeps a rendered list in sync.
import { renderFeedItem } from "./render.js";

const POLL_MS = 3000;

export function startFeed(container, { limit = 25, onOpen = () => {}, onNew = () => {} } = {}) {
  const items = new Map();
  let since = 0;
  let firstLoad = true;

  async function poll() {
    try {
      const response = await fetch(`/api/sms/feed?since=${since}`);
      if (!response.ok) return;
      const { items: incoming } = await response.json();
      if (incoming.length) {
        for (const item of incoming) items.set(item.id, item);
        since = Math.max(since, ...incoming.map((i) => i.received_at));
        render(new Set(firstLoad ? [] : incoming.map((i) => i.id)));
        if (!firstLoad) onNew(incoming[0]);
      }
      firstLoad = false;
    } catch { /* offline: try again next tick */ }
  }

  function render(freshIds) {
    const sorted = [...items.values()].sort((a, b) => b.received_at - a.received_at).slice(0, limit);
    container.replaceChildren(...sorted.map((item) => renderFeedItem(item, onOpen, freshIds.has(item.id))));
  }

  poll();
  return setInterval(poll, POLL_MS);
}
