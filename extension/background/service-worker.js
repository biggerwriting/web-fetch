/**
 * service-worker.js
 *
 * Responsibilities:
 *  1. Receive CAPTURE messages from content scripts
 *  2. POST each capture to http://localhost:8765/api/captures
 *  3. If server is unreachable, queue in chrome.storage.local
 *  4. On startup, flush offline queue
 */

const API_BASE = 'http://localhost:8765/api';
const QUEUE_KEY = 'capture_queue';
const MAX_QUEUE = 500;

// ── startup: flush any offline queue ─────────────────────────────────────────

self.addEventListener('activate', (event) => {
  event.waitUntil(flushQueue());
});

// ── message handler ───────────────────────────────────────────────────────────

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  // ── Image blob from extension ─────────────────────────────────────────────
  if (msg.type === 'IMG_BLOB') {
    sendImageBlob(msg).catch(() => {});
    return false; // fire-and-forget，不 sendResponse
  }

  // ── History: note detail ──────────────────────────────────────────────────
  if (msg.type === 'NOTE_DETAIL') {
    sendHistoryData('/history/note-detail', msg.note).catch(() => {});
    return false;
  }

  // ── History: comments ─────────────────────────────────────────────────────
  if (msg.type === 'COMMENTS') {
    sendHistoryData('/history/comments', {
      note_id:  msg.note_id,
      comments: msg.comments,
    }).catch(() => {});
    return false;
  }

  // ── History: author profile ───────────────────────────────────────────────
  if (msg.type === 'PROFILE') {
    sendHistoryData('/history/profile', msg.profile).catch(() => {});
    return false;
  }

  // ── History: user posts (profile page) ───────────────────────────────────
  if (msg.type === 'USER_POSTS') {
    if (msg.user_id) {
      sendHistoryData('/history/profile-posts', {
        user_id: msg.user_id,
        posts:   msg.posts,
      }).catch(() => {});
    }
    return false;
  }

  if (msg.type !== 'CAPTURE') return false;

  // XHS: msg.notes is an array of note objects
  if (msg.platform === 'xhs' && Array.isArray(msg.notes)) {
    Promise.all(msg.notes.map(note => sendCapture(noteToPayload(note))))
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true; // keep channel open for async response
  }

  // Generic web page
  if (msg.platform === 'web') {
    sendCapture(webToPayload(msg))
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  return false;
});

// ── send one capture to FastAPI ───────────────────────────────────────────────

async function sendCapture(payload) {
  try {
    const resp = await fetch(`${API_BASE}/captures`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    await flushQueue(); // opportunistically flush queue on success
    return await resp.json();
  } catch (_err) {
    await enqueue(payload);
    return null;
  }
}

// ── send one image blob to FastAPI ────────────────────────────────────────────

async function sendImageBlob(msg) {
  await fetch(`${API_BASE}/img-cache`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      url:     msg.url,
      note_id: msg.note_id,
      data:    msg.data,
    }),
  });
}

// ── send history data to FastAPI ──────────────────────────────────────────────

async function sendHistoryData(path, payload) {
  await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

// ── offline queue helpers ─────────────────────────────────────────────────────

async function enqueue(payload) {
  const { [QUEUE_KEY]: queue = [] } = await chrome.storage.local.get(QUEUE_KEY);
  const trimmed = queue.slice(-(MAX_QUEUE - 1)); // keep newest MAX_QUEUE-1
  trimmed.push(payload);
  await chrome.storage.local.set({ [QUEUE_KEY]: trimmed });
}

async function flushQueue() {
  const { [QUEUE_KEY]: queue = [] } = await chrome.storage.local.get(QUEUE_KEY);
  if (queue.length === 0) return;

  try {
    const resp = await fetch(`${API_BASE}/captures/batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: queue }),
    });
    if (resp.ok) {
      await chrome.storage.local.set({ [QUEUE_KEY]: [] });
    }
  } catch (_err) {
    // Server still down — leave queue as-is
  }
}

// ── payload builders ──────────────────────────────────────────────────────────

function noteToPayload(note) {
  return {
    url: note.url || `https://www.xiaohongshu.com/explore/${note.note_id}`,
    platform: 'xhs',
    page_type: 'note',
    title: note.title || '',
    summary: note.desc || '',
    raw_json: note,
    platform_data: {
      note_id: note.note_id || '',
      author_name: note.author_name || '',
      author_id: note.author_id || '',
      likes: note.likes || 0,
      collects: note.collects || 0,
      comments: note.comments || 0,
      tags: note.tags || [],
      images: note.images || [],
      video_url: note.video_url || null,
    },
  };
}

function webToPayload(msg) {
  return {
    url: msg.url,
    platform: 'web',
    page_type: 'page',
    title: msg.title || '',
    summary: msg.summary || '',
    raw_json: {},
    platform_data: {
      og_image: msg.og_image || '',
      main_text: (msg.main_text || '').slice(0, 2000),
    },
  };
}
