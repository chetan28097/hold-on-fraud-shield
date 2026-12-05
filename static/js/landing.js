import { startFeed } from "./feed.js";

const observer = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (entry.isIntersecting) {
      entry.target.classList.add("in");
      observer.unobserve(entry.target);
    }
  }
}, { threshold: 0.15 });
document.querySelectorAll(".reveal").forEach((node) => observer.observe(node));

const landingFeed = document.getElementById("landing-feed");
if (landingFeed) {
  startFeed(landingFeed, { limit: Number(landingFeed.dataset.limit || 3), onOpen: () => { location.href = "/live"; } });
}
