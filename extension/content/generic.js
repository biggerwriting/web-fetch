/**
 * generic.js — DOM capture for all non-XHS pages.
 * Runs at document_idle (after page fully loaded).
 *
 * Skips: chrome://, about:, extension pages, localhost.
 */

(function () {
  const url = location.href;

  // Skip non-HTTP pages and local server itself
  if (!/^https?:\/\//.test(url)) return;
  if (/localhost|127\.0\.0\.1/.test(url)) return;
  if (url.includes('xiaohongshu.com')) return; // handled by xhs scripts

  const title = document.title || '';

  const getMeta = (selectors) => {
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const val = el?.getAttribute('content') || el?.textContent;
      if (val?.trim()) return val.trim();
    }
    return '';
  };

  const summary = getMeta([
    'meta[name="description"]',
    'meta[property="og:description"]',
    'meta[name="twitter:description"]',
  ]);

  const og_image = getMeta([
    'meta[property="og:image"]',
    'meta[name="twitter:image"]',
  ]);

  // Extract main text from common article containers, fallback to body
  const mainSelectors = [
    'article', 'main', '[role="main"]',
    '.article-content', '.post-content', '.entry-content',
    '#content', '#main-content',
  ];
  let mainText = '';
  for (const sel of mainSelectors) {
    const el = document.querySelector(sel);
    if (el) {
      mainText = el.innerText || '';
      break;
    }
  }
  if (!mainText) mainText = document.body?.innerText || '';
  mainText = mainText.replace(/\s+/g, ' ').trim().slice(0, 2000);

  chrome.runtime.sendMessage({
    type: 'CAPTURE',
    platform: 'web',
    url,
    title,
    summary,
    og_image,
    main_text: mainText,
  });
})();
