/**
 * xhs-bridge.js — ISOLATED world bridge.
 * Listens for postMessage from xhs-main.js and forwards to service worker.
 */

window.addEventListener('message', (event) => {
  // Only accept messages from the same page
  if (event.source !== window) return;
  if (!event.data?.__xhsCapture) return;

  chrome.runtime.sendMessage({
    type: 'CAPTURE',
    platform: 'xhs',
    notes: event.data.notes,
    source_url: event.data.source_url,
  });
});
