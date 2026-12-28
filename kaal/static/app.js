"use strict";

// Forms: show that something is happening, and prevent double submits.
document.addEventListener("submit", (event) => {
  const button = event.target.querySelector("button");
  if (!event.target.dataset.busy || !button) return;
  button.dataset.label = button.textContent;
  button.textContent = event.target.dataset.busy;
  button.disabled = true;
});
// Coming back with the browser's Back button restores the page as it was left.
window.addEventListener("pageshow", () => {
  for (const button of document.querySelectorAll("button[data-label]")) {
    button.textContent = button.dataset.label;
    button.disabled = false;
  }
});

// Set page: refresh the live part until the set is finished.
const live = document.getElementById("live");
if (live) {
  const offline = document.getElementById("offline");
  let current = null;

  const refresh = async () => {
    if (!live.querySelector("[data-active]")) return;
    try {
      const response = await fetch(live.dataset.url);
      if (!response.ok) throw new Error(response.status);
      const html = await response.text();
      offline.hidden = true;
      if (html !== current) {
        const focused = live.contains(document.activeElement) && document.activeElement.id;
        live.innerHTML = html; // rendered and escaped by the server
        current = html;
        if (focused) document.getElementById(focused)?.focus({ preventScroll: true });
      }
    } catch {
      offline.hidden = false;
    }
    setTimeout(refresh, document.hidden ? 15000 : 3000);
  };
  setTimeout(refresh, 1500);
}

// Thumbnails come from other sites; when one is gone, leave the plain placeholder.
const hideBroken = (image) => { image.hidden = true; };
document.addEventListener("error", (event) => {
  if (event.target instanceof HTMLImageElement) hideBroken(event.target);
}, true);
for (const image of document.images) {
  if (image.complete && !image.naturalWidth && image.loading !== "lazy") hideBroken(image);
}
