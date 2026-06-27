/**
 * xhs-main.js — runs in MAIN world, intercepts XHS API responses.
 *
 * Watched endpoints:
 *   edith.xiaohongshu.com/api/sns/web/v1/search/notes   (search results)
 *   edith.xiaohongshu.com/api/sns/web/v4/note/feed       (note feed / detail)
 *   edith.xiaohongshu.com/api/sns/web/v1/homefeed        (homepage feed)
 */

// ── 图片 blob 缓存 ────────────────────────────────────────────────────────────

// Map: image CDN URL → note_id（等待浏览器加载后发送 blob）
const pendingImageUrls = new Map();

// 监听浏览器实际加载的图片资源条目
const _imgObserver = new PerformanceObserver((list) => {
  for (const entry of list.getEntries()) {
    if (entry.initiatorType !== 'img') continue;
    const url = entry.name;
    if (!pendingImageUrls.has(url)) continue;

    const note_id = pendingImageUrls.get(url);
    pendingImageUrls.delete(url);

    // 图片已在浏览器 HTTP 缓存，用 force-cache 读取，不发新 CDN 请求
    fetch(url, { cache: 'force-cache' })
      .then(r => r.blob())
      .then(blob => new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onloadend = () => resolve(reader.result); // "data:image/...;base64,..."
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      }))
      .then(dataUrl => {
        window.postMessage(
          { __xhsImgBlob: true, url, note_id, data: dataUrl },
          '*'
        );
      })
      .catch(() => {}); // CORS 失败或其他错误：静默跳过
  }
});
_imgObserver.observe({ type: 'resource', buffered: true });

// ─────────────────────────────────────────────────────────────────────────────

const XHS_API_PATTERNS = [
  '/api/sns/web/v1/search/notes',
  '/api/sns/web/v4/note/feed',
  '/api/sns/web/v1/homefeed',
];

function isXhsApiUrl(url) {
  if (!url || !url.includes('edith.xiaohongshu.com')) return false;
  return XHS_API_PATTERNS.some(p => url.includes(p));
}

// ── count normalizer (mirrors Python _parse_count) ───────────────────────────

function parseCount(raw) {
  if (raw == null || raw === false) return 0;
  const s = String(raw).trim();
  if (!s || ['0', '—', '-', 'false', 'null'].includes(s)) return 0;
  if (s.includes('亿')) return Math.round(parseFloat(s) * 1e8);
  if (s.includes('万')) return Math.round(parseFloat(s) * 1e4);
  return parseInt(s, 10) || 0;
}

// ── extract notes from one API response body ──────────────────────────────────

function extractNotes(data) {
  const items =
    data?.data?.items ||
    data?.items ||
    [];

  const notes = [];
  const seen = new Set();

  for (const item of items) {
    const card = item.note_card || item;
    const note_id = String(item.id || card.note_id || '');
    if (!note_id || seen.has(note_id)) continue;
    seen.add(note_id);

    // Cover
    const cover = card.cover || {};
    const cover_url = cover.url_default || cover.url_pre || '';

    // Images — prefer WB_DFT scene
    const images = [];
    for (const img of card.image_list || []) {
      const info = (img.info_list || []).find(i => i.image_scene === 'WB_DFT');
      if (info?.url) images.push(info.url);
      else if (img.url) images.push(img.url);
    }
    if (images.length === 0 && cover_url) images.push(cover_url);

    // Video URL (h264 preferred)
    let video_url = null;
    const streams = card.video?.media?.stream || {};
    const h264 = streams.h264?.[0];
    if (h264) video_url = h264.master_url || h264.backup_urls?.[0] || null;

    // Counts
    const interact = card.interact_info || {};
    // Key-safe count extraction — mirrors Python _take_count: checks key existence, not value truthiness
    const _get = (obj, ...keys) => {
      for (const k of keys) if (k in obj) return obj[k];
      return undefined;
    };
    const likes    = parseCount(_get(interact, 'liked_count',     'like_count'));
    const collects = parseCount(_get(interact, 'collected_count', 'collect_count'));
    const comments = parseCount(_get(interact, 'comment_count',   'comments_count'));

    // Author
    const user = card.user || {};

    // Tags
    const tags = (card.tag_list || []).map(t => t.name).filter(Boolean);

    notes.push({
      note_id,
      title:       card.display_title || card.title || '',
      desc:        card.desc || '',
      author_name: user.nickname || user.nick_name || '',
      author_id:   user.user_id || '',
      likes,
      collects,
      comments,
      tags,
      images,
      video_url,
      url: `https://www.xiaohongshu.com/explore/${note_id}`,
    });

    // 把该笔记的图片 URL 加入待观察队列
    // PerformanceObserver 会在浏览器实际加载图片后触发，届时再读缓存
    for (const imgUrl of images) {
      if (imgUrl) pendingImageUrls.set(imgUrl, note_id);
    }
  }
  return notes;
}

// ── intercept window.fetch ────────────────────────────────────────────────────

const _origFetch = window.fetch;
window.fetch = async function (...args) {
  const response = await _origFetch.apply(this, args);
  const url = typeof args[0] === 'string' ? args[0] : args[0]?.url || '';

  if (isXhsApiUrl(url)) {
    response.clone().json().then(data => {
      const notes = extractNotes(data);
      if (notes.length > 0) {
        window.postMessage(
          { __xhsCapture: true, notes, source_url: url },
          '*'
        );
      }
    }).catch(() => {});
  }

  return response;
};

// ── intercept XMLHttpRequest ──────────────────────────────────────────────────

const _origOpen = XMLHttpRequest.prototype.open;
const _origSend = XMLHttpRequest.prototype.send;

XMLHttpRequest.prototype.open = function (method, url, ...rest) {
  this.__xhs_url = url;
  return _origOpen.apply(this, [method, url, ...rest]);
};

XMLHttpRequest.prototype.send = function (...args) {
  if (this.__xhs_url && isXhsApiUrl(this.__xhs_url)) {
    this.addEventListener('load', () => {
      try {
        const data = JSON.parse(this.responseText);
        const notes = extractNotes(data);
        if (notes.length > 0) {
          window.postMessage(
            { __xhsCapture: true, notes, source_url: this.__xhs_url },
            '*'
          );
        }
      } catch (_e) {}
    });
  }
  return _origSend.apply(this, args);
};
