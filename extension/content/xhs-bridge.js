/**
 * xhs-bridge.js — ISOLATED world bridge.
 * Listens for postMessage from xhs-main.js and forwards to service worker.
 */

window.addEventListener('message', (event) => {
  // Only accept messages from the same page
  if (event.source !== window) return;

  // ── Note capture ─────────────────────────────────────────────────────────
  if (event.data?.__xhsCapture) {
    chrome.runtime.sendMessage({
      type: 'CAPTURE',
      platform: 'xhs',
      notes: event.data.notes,
      source_url: event.data.source_url,
    });
    return;
  }

  // ── Image blob ───────────────────────────────────────────────────────────
  if (event.data?.__xhsImgBlob) {
    chrome.runtime.sendMessage({
      type: 'IMG_BLOB',
      url:     event.data.url,
      note_id: event.data.note_id,
      data:    event.data.data,   // base64 data URL
    });
    return;
  }

  // ── Note detail (full content) ────────────────────────────────────────────
  if (event.data?.__xhsNoteDetail) {
    chrome.runtime.sendMessage({
      type: 'NOTE_DETAIL',
      note: event.data.note,
    });
    return;
  }

  // ── Comments ──────────────────────────────────────────────────────────────
  if (event.data?.__xhsComments) {
    chrome.runtime.sendMessage({
      type:     'COMMENTS',
      note_id:  event.data.note_id,
      comments: event.data.comments,
    });
    return;
  }

  // ── Author profile ────────────────────────────────────────────────────────
  if (event.data?.__xhsProfile) {
    chrome.runtime.sendMessage({
      type:    'PROFILE',
      profile: event.data.profile,
    });
    return;
  }

  // ── User posts (profile page) ─────────────────────────────────────────────
  if (event.data?.__xhsUserPosts) {
    chrome.runtime.sendMessage({
      type:    'USER_POSTS',
      user_id: event.data.user_id,
      posts:   event.data.posts,
    });
    return;
  }
});
