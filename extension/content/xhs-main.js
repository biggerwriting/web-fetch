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

// ── 新增：帖子详情 / 评论 / 主页 ─────────────────────────────────────────────

const XHS_DETAIL_PATTERNS    = ['/api/sns/web/v1/feed', '/api/sns/web/v4/note/detail'];
const XHS_COMMENT_PATTERNS   = ['/api/sns/web/v2/comment/page', '/api/sns/web/v1/comment/page'];
const XHS_PROFILE_PATTERNS   = [
  '/api/sns/web/v1/user/otherinfo',   // confirmed from user-xhs.txt
  '/api/sns/web/v2/user/otherinfo',
];
const XHS_USERPOSTS_PATTERNS = [
  '/api/sns/web/v1/user_posted',      // confirmed from user-xhs.txt (underscore, not slash)
  '/api/sns/web/v2/user/posted',
];

function isDetailUrl(url)    { return url && XHS_DETAIL_PATTERNS.some(p => url.includes(p)); }
function isCommentUrl(url)   { return url && XHS_COMMENT_PATTERNS.some(p => url.includes(p)); }
function isProfileUrl(url)   { return url && XHS_PROFILE_PATTERNS.some(p => url.includes(p)); }
function isUserPostsUrl(url) { return url && XHS_USERPOSTS_PATTERNS.some(p => url.includes(p)); }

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

// ── extract note detail (full content) ───────────────────────────────────────

function extractNoteDetail(data, sourceUrl) {
  // Support both single-item and list response structures
  const items = data?.data?.items || data?.items || [];
  const single = data?.data?.note_card
    ? [{ note_card: data.data.note_card, id: data.data.note_id }]
    : [];
  const all = items.length > 0 ? items : single;

  for (const item of all) {
    const card = item.note_card || item;
    const note_id = String(item.id || card.note_id || card.id || '');
    if (!note_id) continue;

    const images = [];
    for (const img of card.image_list || []) {
      const info = (img.info_list || []).find(i => i.image_scene === 'WB_DFT');
      if (info?.url) images.push(info.url);
      else if (img.url) images.push(img.url);
    }
    if (images.length === 0) {
      const cover = card.cover || {};
      const cu = cover.url_default || cover.url_pre || '';
      if (cu) images.push(cu);
    }

    let video_url = null;
    const h264 = card.video?.media?.stream?.h264?.[0];
    if (h264) video_url = h264.master_url || h264.backup_urls?.[0] || null;

    const interact = card.interact_info || {};
    const _get = (obj, ...keys) => { for (const k of keys) if (k in obj) return obj[k]; };
    const user = card.user || {};

    const note = {
      note_id,
      title:          card.display_title || card.title || '',
      full_content:   card.desc || '',
      images,
      video_url,
      author_id:      user.user_id || '',
      author_name:    user.nickname || user.nick_name || '',
      likes:          parseCount(_get(interact, 'liked_count', 'like_count')),
      collects:       parseCount(_get(interact, 'collected_count', 'collect_count')),
      comments_count: parseCount(_get(interact, 'comment_count', 'comments_count')),
      tags:           (card.tag_list || []).map(t => t.name).filter(Boolean),
      source_url:     sourceUrl || `https://www.xiaohongshu.com/explore/${note_id}`,
    };

    if (note.full_content || note.title) {
      window.postMessage({ __xhsNoteDetail: true, note }, '*');
      // Queue images for caching via existing PerformanceObserver pipeline
      for (const imgUrl of images) {
        if (imgUrl) pendingImageUrls.set(imgUrl, note_id);
      }
    }
  }
}

// ── extract comments ──────────────────────────────────────────────────────────

function extractComments(data, sourceUrl) {
  // note_id may be in URL query params (?note_id=xxx) or in the response body
  let note_id = data?.data?.note_id || data?.note_id || '';
  if (!note_id && sourceUrl) {
    try {
      const params = new URL(sourceUrl).searchParams;
      note_id = params.get('note_id') || params.get('source_note_id') || '';
    } catch (_) {}
  }
  const rawComments = data?.data?.comments || data?.comments || [];
  if (!note_id || rawComments.length === 0) return;

  const comments = rawComments.map(c => ({
    author_name:   c.user_info?.nickname || c.user?.nickname || '',
    author_avatar: c.user_info?.image    || c.user?.image    || '',
    content:       c.content || '',
    likes:         parseCount(c.like_count),
    created_at:    c.create_time
      ? new Date(Number(c.create_time) * 1000).toISOString()
      : '',
  }));

  window.postMessage({ __xhsComments: true, note_id, comments }, '*');
}

// ── extract user profile ──────────────────────────────────────────────────────

function extractUserProfile(data, sourceUrl) {
  // Response per user-xhs.txt: data.data.basic_info + data.data.interactions[]
  // user_id is NOT in the response body — must be taken from URL ?target_user_id=
  const basic        = data?.data?.basic_info || {};
  const interactions = data?.data?.interactions || [];

  let user_id = '';
  if (sourceUrl) {
    try {
      const params = new URL(sourceUrl).searchParams;
      user_id = params.get('target_user_id') || params.get('user_id') || '';
    } catch (_) {}
  }
  if (!user_id) return; // can't identify without user_id

  const fansObj        = interactions.find(i => i.type === 'fans');
  const followsObj     = interactions.find(i => i.type === 'follows');
  const interactionObj = interactions.find(i => i.type === 'interaction');

  const profile = {
    user_id,
    nickname:    basic.nickname    || '',
    avatar_url:  basic.imageb      || basic.images || '',  // imageb = larger avatar
    bio:         basic.desc        || '',
    fans:        parseCount(fansObj?.count        || 0),
    following:   parseCount(followsObj?.count     || 0),
    red_id:      basic.red_id      || '',
    ip_location: basic.ip_location || '',
    total_likes: parseCount(interactionObj?.count || 0),
    gender:      basic.gender      || 0,
    posts:       [],
  };

  window.postMessage({ __xhsProfile: true, profile }, '*');
}

// ── extract user posts (from profile page) ────────────────────────────────────

function extractUserPosts(data, sourceUrl) {
  const notes = data?.data?.notes || data?.notes || [];
  if (notes.length === 0) return;

  // Extract user_id from URL query string (?user_id=xxx or ?target_user_id=xxx)
  let user_id = '';
  try {
    const u = new URL(sourceUrl);
    user_id = u.searchParams.get('user_id') || u.searchParams.get('target_user_id') || '';
  } catch (_) {}

  // user_posted API embeds user info in each note's .user field — use first note
  const firstUser = notes[0]?.user || {};
  if (user_id && (firstUser.nickname || firstUser.nick_name)) {
    window.postMessage({
      __xhsProfile: true,
      profile: {
        user_id,
        nickname:   firstUser.nickname  || firstUser.nick_name || '',
        avatar_url: firstUser.avatar    || firstUser.imageb    || '',
        bio:        '',
        fans:       0,
        following:  0,
        red_id:     '',
        ip_location: '',
        total_likes: 0,
        gender:     0,
        posts:      [],
      }
    }, '*');
  }

  const posts = notes.map(n => {
    // Cover: prefer WB_DFT from info_list, fall back to url_default / url_pre
    const dftInfo = (n.cover?.info_list || []).find(i => i.image_scene === 'WB_DFT');
    return {
      note_id:   n.note_id || n.id || '',
      title:     n.display_title || n.title || '',
      cover_url: dftInfo?.url || n.cover?.url_default || n.cover?.url_pre || '',
      likes:     parseCount(n.interact_info?.liked_count     || n.interact_info?.like_count),
      collects:  parseCount(n.interact_info?.collected_count || n.interact_info?.collect_count),
    };
  }).filter(p => p.note_id);

  if (posts.length > 0) {
    window.postMessage({ __xhsUserPosts: true, user_id, posts }, '*');
  }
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

  if (isDetailUrl(url)) {
    response.clone().json().then(data => extractNoteDetail(data, url)).catch(() => {});
  }
  if (isCommentUrl(url)) {
    response.clone().json().then(data => extractComments(data, url)).catch(() => {});
  }
  if (isProfileUrl(url)) {
    response.clone().json().then(data => extractUserProfile(data, url)).catch(() => {});
  }
  if (isUserPostsUrl(url)) {
    response.clone().json().then(data => extractUserPosts(data, url)).catch(() => {});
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
  this.addEventListener('load', () => {
    try {
      const data = JSON.parse(this.responseText);
      if (this.__xhs_url && isXhsApiUrl(this.__xhs_url)) {
        const notes = extractNotes(data);
        if (notes.length > 0) {
          window.postMessage(
            { __xhsCapture: true, notes, source_url: this.__xhs_url },
            '*'
          );
        }
      }
      if (this.__xhs_url && isDetailUrl(this.__xhs_url)) {
        extractNoteDetail(data, this.__xhs_url);
      }
      if (this.__xhs_url && isCommentUrl(this.__xhs_url)) {
        extractComments(data, this.__xhs_url);
      }
      if (this.__xhs_url && isProfileUrl(this.__xhs_url)) {
        extractUserProfile(data, this.__xhs_url);
      }
      if (this.__xhs_url && isUserPostsUrl(this.__xhs_url)) {
        extractUserPosts(data, this.__xhs_url);
      }
    } catch (_e) {}
  });
  return _origSend.apply(this, args);
};
