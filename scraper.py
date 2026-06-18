"""
scraper.py — Playwright-based Xiaohongshu search scraper.

Strategy: sort results by newest, intercept XHR responses from
edith.xiaohongshu.com/api/sns/web/v1/search/notes.
Stop scrolling once we encounter posts older than `days` days.
"""

import asyncio
import json
import random
import re
import urllib.parse
from datetime import datetime, date, timedelta
from pathlib import Path

from playwright.async_api import (
    async_playwright,
    Browser,
    BrowserContext,
    Page,
    Response,
)

COOKIES_PATH    = Path.home() / ".xhs" / "cookies.json"   # legacy fallback
BROWSER_PROFILE = Path.home() / ".xhs" / "profile"        # persistent session
XHS_BASE = "https://www.xiaohongshu.com"

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# Delay ranges (seconds) — keep requests low-profile
_DELAY_AFTER_LOAD   = (2.0, 4.0)   # after initial page load
_DELAY_BETWEEN_SCROLL = (3.0, 6.0) # between each scroll
_DELAY_BETWEEN_PROFILES = (2.5, 5.0)  # between author profile fetches


async def _jitter(lo: float, hi: float) -> None:
    """Sleep for a random duration in [lo, hi] seconds."""
    await asyncio.sleep(random.uniform(lo, hi))


# ── helpers ───────────────────────────────────────────────────────────────────

def _parse_count(raw) -> int:
    """
    Normalize any XHS count value to int.
    Handles: '2.9万' → 29000, '1.1亿' → 110000000, '142' → 142,
             0 (int) → 0, None → 0, False → 0, '—' → 0.
    """
    if raw is None or raw is False:
        return 0
    s = str(raw).strip()
    if not s or s in {"0", "—", "-", "false", "False", "null", "None"}:
        return 0
    try:
        if "亿" in s:
            return int(float(s.replace("亿", "").strip()) * 1_0000_0000)
        if "万" in s:
            return int(float(s.replace("万", "").strip()) * 10_000)
        return int(float(s))          # float() first handles "142.0" edge cases
    except (ValueError, AttributeError):
        return 0


def _take_count(*sources_and_keys) -> int:
    """
    None-safe count extractor.  Avoids the `or` trap where integer 0 is falsy.

    Usage:
        _take_count(interact, "liked_count", "like_count",
                    card,    "liked_count", "like_count")

    Scans (dict, key) pairs in order; returns _parse_count of the FIRST value
    whose key exists in its dict (even if that value is 0 or "0").
    Falls back to 0 if nothing found.

    Call signature: alternating dicts and str keys.
    Each dict applies to ALL immediately following keys until the next dict.
    """
    result = 0
    current_dict: dict = {}
    for token in sources_and_keys:
        if isinstance(token, dict):
            current_dict = token
        elif isinstance(token, str) and current_dict is not None:
            if token in current_dict:
                return _parse_count(current_dict[token])
    return result


def _parse_publish_date(corner_tags: list) -> str:
    """
    Extract publish date from corner_tag_info list.
    Handles formats: '06-08' (MM-DD), '3天前', '2小时前'.
    Returns 'YYYY-MM-DD' or '—'.
    """
    today = datetime.now()

    for tag in (corner_tags or []):
        if tag.get("type") != "publish_time":
            continue
        text = tag.get("text", "")

        # "06-08" → resolve year (if date is in the future, use last year)
        if re.match(r"^\d{2}-\d{2}$", text):
            month, day = int(text[:2]), int(text[3:])
            try:
                candidate = datetime(today.year, month, day)
                if candidate.date() > today.date():
                    candidate = datetime(today.year - 1, month, day)
                return candidate.strftime("%Y-%m-%d")
            except ValueError:
                return text

        # "3天前"
        m = re.search(r"(\d+)天前", text)
        if m:
            return (today - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")

        # "2小时前" / "30分钟前" → today
        if "小时前" in text or "分钟前" in text or "刚刚" in text:
            return today.strftime("%Y-%m-%d")

        return text  # fallback: return raw text

    return "—"


def _extract_notes(
    data: dict,
    notes: list[dict],
    seen_ids: set[str],
) -> None:
    """Parse one API response body and append new notes (no cutoff logic here)."""
    items: list = (
        data.get("data", {}).get("items")
        or data.get("items")
        or []
    )

    for item in items:
        card: dict = item.get("note_card") or item
        note_id: str = str(item.get("id") or card.get("note_id") or "")
        if not note_id or note_id in seen_ids:
            continue
        seen_ids.add(note_id)

        # Cover image
        cover: dict = card.get("cover") or {}
        cover_url: str = cover.get("url_default") or cover.get("url_pre") or ""

        # All images
        image_urls: list[str] = []
        for img in card.get("image_list") or []:
            for info in img.get("info_list") or []:
                if info.get("image_scene") == "WB_DFT":
                    image_urls.append(info["url"])
                    break

        # Interaction counts — _take_count handles "2.9万", "142", 0, None
        interact: dict = card.get("interact_info") or {}
        likes    = _take_count(interact, "liked_count",     "like_count")
        collects = _take_count(interact, "collected_count", "collect_count")
        comments = _take_count(interact, "comment_count",   "comments_count")

        # Author
        user: dict = card.get("user") or {}
        author          = user.get("nickname") or user.get("nick_name") or "—"
        author_avatar   = user.get("avatar") or ""
        author_user_id  = user.get("user_id") or ""

        # Date from corner_tag_info
        pub_date_str = _parse_publish_date(card.get("corner_tag_info") or [])

        notes.append(
            {
                "id":            note_id,
                "title":         card.get("display_title") or card.get("title") or "（无标题）",
                "published_at":  pub_date_str,
                "likes":         likes,
                "collects":      collects,
                "comments":      comments,
                "author":          author,
                "author_user_id":  author_user_id,
                "author_avatar":   author_avatar,
                "cover_url":       cover_url,
                "image_urls":    image_urls,
                "type":          card.get("type", "normal"),
                "url":           f"{XHS_BASE}/explore/{note_id}",
            }
        )


# ── viral helpers ────────────────────────────────────────────────────────────

async def _fetch_fan_count(page: Page, user_id: str) -> int:
    """
    Visit a user profile page and extract follower count.
    Uses a visible browser (headless=False) to bypass XHS bot detection.
    Returns -1 if count cannot be determined.
    """
    try:
        await page.goto(
            f"{XHS_BASE}/user/profile/{user_id}",
            wait_until="load",
            timeout=20_000,
        )
        # Wait for JS to render the stats panel
        await _jitter(2.5, 4.5)

        body_text = await page.inner_text("body")

        # Strategy 1: regex on full body text  "278\n粉丝" or "278 粉丝"
        m = re.search(r"([\d.]+\s*[万亿]?)\s*[\s\n]*粉丝", body_text)
        if m:
            return _parse_count(m.group(1).strip())

        # Strategy 2: DOM — previousElementSibling of the '粉丝' label
        count_text = await page.evaluate("""() => {
            for (const el of document.querySelectorAll('*')) {
                if (el.children.length === 0
                    && (el.innerText || '').trim() === '粉丝') {
                    const prev = el.previousElementSibling;
                    if (prev) return prev.innerText.trim();
                    // Try grandparent's previous sibling
                    const par = el.parentElement;
                    if (par && par.previousElementSibling)
                        return par.previousElementSibling.innerText.trim();
                }
            }
            return null;
        }""")
        return _parse_count(count_text) if count_text else -1

    except Exception:
        return -1


async def enrich_with_viral_data(
    notes: list[dict],
    max_fans_threshold: int = 50_000,
) -> None:
    """
    Fetch follower counts for each unique author (visible browser to bypass
    XHS bot detection).  Browser window can be minimised while running.
    Adds fans / viral_score / is_viral to each note in-place.
    """
    user_ids = list({
        n["author_user_id"]
        for n in notes
        if n.get("author_user_id")
    })
    if not user_ids:
        return

    print(
        f"\n🌐 打开浏览器窗口抓取 {len(user_ids)} 位作者粉丝数…"
        "\n   💡 可最小化浏览器窗口，继续使用电脑"
        "\n   ✋ 抓取完成后浏览器保持打开，请手动关闭\n"
    )

    fan_cache: dict[str, int] = {}

    # Use persistent profile so no re-login needed.
    # headless=False bypasses XHS bot detection on profile pages.
    p = await async_playwright().start()
    ctx: BrowserContext = await p.chromium.launch_persistent_context(
        str(BROWSER_PROFILE),
        headless=False,
        user_agent=_UA,
        viewport={"width": 1000, "height": 750},
        args=["--window-position=80,80"],
    )
    page: Page = ctx.pages[0] if ctx.pages else await ctx.new_page()

    # Warm up via homepage
    await page.goto(XHS_BASE, wait_until="load", timeout=20_000)
    await _jitter(1.5, 3.0)

    for i, uid in enumerate(user_ids, 1):
        fans = await _fetch_fan_count(page, uid)
        fan_cache[uid] = fans
        label = "—" if fans < 0 else (
            f"{fans/10000:.1f}万" if fans >= 10000 else str(fans)
        )
        print(f"  [{i}/{len(user_ids)}] {uid[:16]}…  粉丝: {label}")
        if i < len(user_ids):
            await _jitter(*_DELAY_BETWEEN_PROFILES)

    # Do NOT close context — leave browser window open for user
    print("\n✅ 粉丝数抓取完成！浏览器窗口已保持打开，用完后手动关闭即可。\n")

    # Enrich each note
    for note in notes:
        uid   = note.get("author_user_id", "")
        fans  = fan_cache.get(uid, -1)
        total = note["likes"] + note.get("collects", 0) + note.get("comments", 0)

        note["fans"]        = fans
        note["viral_score"] = round(total / max(fans, 1), 4) if fans > 0 else 0.0
        note["is_viral"]    = (
            0 < fans < max_fans_threshold and note["viral_score"] > 1.0
        )


# ── public API ────────────────────────────────────────────────────────────────

async def login() -> None:
    """
    Open a visible browser with a persistent profile.
    User logs in once; session is saved to BROWSER_PROFILE for all future runs.
    """
    BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        ctx: BrowserContext = await p.chromium.launch_persistent_context(
            str(BROWSER_PROFILE),
            headless=False,
            user_agent=_UA,
            viewport={"width": 1280, "height": 900},
        )
        page: Page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(XHS_BASE)

        print("\n请在打开的浏览器中完成登录（扫码或账号密码均可）。")
        print("登录成功并看到首页后，回到终端按 [Enter] 关闭浏览器…\n")
        input()

        await ctx.close()

    print(f"✅ 登录状态已保存到: {BROWSER_PROFILE}\n"
          "   下次运行无需重新登录（会话有效期约 30 天）\n")


async def search(
    keyword: str,
    days: int = 7,
    top: int = 10,
    max_scrolls: int = 6,
) -> list[dict]:
    """
    Search XHS notes, filter to posts within `days` days, return top-N by likes.
    Raises FileNotFoundError if not logged in yet.
    """
    if not BROWSER_PROFILE.exists():
        raise FileNotFoundError("未找到登录信息，请先运行 `python cli.py login`")

    cutoff: date = (datetime.now() - timedelta(days=days)).date()

    all_notes: list[dict] = []
    seen_ids: set[str] = set()

    qs = urllib.parse.urlencode(
        # "general" = XHS recommended/popular sort — gives high-liked posts first.
        # We collect several pages then filter by date client-side.
        {"keyword": keyword, "type": "51", "sort": "general"}
    )
    search_url = f"{XHS_BASE}/search_result?{qs}"

    async with async_playwright() as p:
        ctx: BrowserContext = await p.chromium.launch_persistent_context(
            str(BROWSER_PROFILE),
            headless=True,
            user_agent=_UA,
            viewport={"width": 1280, "height": 900},
        )
        page: Page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        api_queue: asyncio.Queue = asyncio.Queue()

        async def _on_response(resp: Response) -> None:
            if (
                "xiaohongshu.com" in resp.url
                and "search/notes" in resp.url
                and resp.status == 200
            ):
                try:
                    body = await resp.json()
                    await api_queue.put(body)
                except Exception:
                    pass

        page.on("response", _on_response)

        # Initial load
        await page.goto(search_url, wait_until="networkidle", timeout=30_000)
        await _jitter(*_DELAY_AFTER_LOAD)

        while not api_queue.empty():
            _extract_notes(await api_queue.get(), all_notes, seen_ids)

        # Scroll for more pages
        for _ in range(max_scrolls):
            prev = len(all_notes)
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await _jitter(*_DELAY_BETWEEN_SCROLL)

            while not api_queue.empty():
                _extract_notes(await api_queue.get(), all_notes, seen_ids)

            if len(all_notes) == prev:
                break  # no new posts — list exhausted

        await ctx.close()

    # Client-side date filter → sort by likes → top N
    def _in_window(n: dict) -> bool:
        d = n["published_at"]
        if d == "—":
            return True  # unknown date: keep it
        try:
            return datetime.strptime(d, "%Y-%m-%d").date() >= cutoff
        except ValueError:
            return True

    filtered = [n for n in all_notes if _in_window(n)]
    filtered.sort(key=lambda n: n["likes"], reverse=True)
    return filtered[:top]


# ── deep fetch ────────────────────────────────────────────────────────────────

async def _extract_note_content(page: Page) -> str:
    """Extract full text body from a note detail page."""
    # Try to click "全文" expand button
    try:
        for sel in (".expand", "#detail-desc .expand", "[class*='expand']"):
            btn = await page.query_selector(sel)
            if btn:
                await btn.click()
                await asyncio.sleep(0.8)
                break
    except Exception:
        pass

    for sel in ("#detail-desc", ".note-content .desc", ".desc", ".content .desc"):
        el = await page.query_selector(sel)
        if el:
            text = (await el.inner_text()).strip()
            if text:
                return text
    return ""


async def _extract_note_images(page: Page) -> list[str]:
    """Extract all image URLs from note page (filters avatars/icons)."""
    return await page.evaluate(
        """() => {
            const seen = new Set();
            const result = [];
            const imgs = document.querySelectorAll(
                '.swiper-slide img, .carousel img, .note-slider img, .media-container img'
            );
            imgs.forEach(img => {
                const src = img.src || img.dataset.src || '';
                if (src && !seen.has(src)
                    && !src.includes('avatar')
                    && !src.includes('icon')
                    && (src.startsWith('http'))) {
                    seen.add(src);
                    result.push(src);
                }
            });
            return result;
        }"""
    )


async def _extract_comments(page: Page, max_comments: int = 15) -> list[dict]:
    """Scroll into comments section and extract top comments."""
    await page.evaluate("window.scrollBy(0, window.innerHeight * 2)")
    await asyncio.sleep(1.5)

    return await page.evaluate(
        f"""() => {{
            const results = [];
            const items = document.querySelectorAll(
                '.comment-item, [class*="commentItem"], [class*="comment-item"]'
            );
            for (let i = 0; i < Math.min(items.length, {max_comments}); i++) {{
                const item = items[i];
                const authorEl = item.querySelector(
                    '.author-name, .nickname, [class*="nickname"], [class*="authorName"]'
                );
                const contentEl = item.querySelector(
                    '.content, .comment-content, [class*="content"]'
                );
                const likesEl = item.querySelector(
                    '.count, .like-count, [class*="count"]'
                );
                const timeEl = item.querySelector(
                    '.date, .time, [class*="date"], [class*="time"]'
                );
                const content = contentEl ? contentEl.innerText.trim() : '';
                if (content) {{
                    results.push({{
                        author_name:  authorEl  ? authorEl.innerText.trim()  : '',
                        author_avatar: '',
                        content:      content,
                        likes:        parseInt(
                            (likesEl ? likesEl.innerText.trim() : '0')
                                .replace(/[^0-9]/g, '') || '0'
                        ) || 0,
                        created_at:   timeEl ? timeEl.innerText.trim() : '',
                    }});
                }}
            }}
            return results;
        }}"""
    )


async def _navigate_to_author(page: Page) -> bool:
    """Click the author avatar/name to navigate to their profile page."""
    for sel in (
        ".author-wrapper .name",
        ".note-user .nickname",
        ".user-info .name",
        "[class*='author'] [class*='nickname']",
        "[class*='author'] [class*='name']",
    ):
        try:
            el = await page.query_selector(sel)
            if el:
                await el.click()
                await page.wait_for_load_state("networkidle", timeout=15_000)
                return True
        except Exception:
            continue
    return False


async def _extract_author_info(page: Page) -> dict:
    """Extract author profile data from their profile page."""
    await asyncio.sleep(1.5)

    raw = await page.evaluate(
        """() => {
            function findCountNear(label) {
                for (const el of document.querySelectorAll('*')) {
                    if (el.children.length === 0
                            && (el.innerText || '').trim() === label) {
                        const prev = el.previousElementSibling;
                        if (prev) return prev.innerText.trim();
                        const par = el.parentElement;
                        if (par && par.previousElementSibling)
                            return par.previousElementSibling.innerText.trim();
                    }
                }
                return '0';
            }
            const nameEl    = document.querySelector(
                '.user-nickname, .nickname, [class*="nickname"]'
            );
            const bioEl     = document.querySelector(
                '.user-desc, .bio, [class*="desc"]'
            );
            const avatarEl  = document.querySelector(
                '.avatar img, .user-avatar img, [class*="avatar"] img'
            );
            const noteItems = document.querySelectorAll(
                '.note-item, [class*="noteItem"], [class*="note-item"]'
            );
            const recentNotes = [];
            for (let i = 0; i < Math.min(noteItems.length, 12); i++) {
                const item     = noteItems[i];
                const titleEl  = item.querySelector('.title, [class*="title"]');
                const coverEl  = item.querySelector('img');
                const likeEl   = item.querySelector('.count, [class*="count"]');
                recentNotes.push({
                    title:     titleEl ? titleEl.innerText.trim() : '',
                    cover_url: coverEl ? (coverEl.src || coverEl.dataset.src || '') : '',
                    likes:     parseInt(
                        (likeEl ? likeEl.innerText.trim() : '0')
                            .replace(/[^0-9]/g, '') || '0'
                    ) || 0,
                });
            }
            return {
                nickname:       nameEl   ? nameEl.innerText.trim()   : '',
                bio:            bioEl    ? bioEl.innerText.trim()     : '',
                avatar_url:     avatarEl ? avatarEl.src               : '',
                fans_raw:       findCountNear('粉丝'),
                following_raw:  findCountNear('关注'),
                likes_raw:      findCountNear('获赞与收藏'),
                recent_notes:   recentNotes,
                profile_url:    window.location.href,
            };
        }"""
    )

    url = raw.get("profile_url", "")
    uid_match = re.search(r"/user/profile/([A-Za-z0-9_]+)", url)
    user_id = uid_match.group(1) if uid_match else ""

    return {
        "user_id": user_id,
        "nickname": raw.get("nickname", ""),
        "bio": raw.get("bio", ""),
        "avatar_url": raw.get("avatar_url", ""),
        "fans": _parse_count(raw.get("fans_raw", "0")),
        "following": _parse_count(raw.get("following_raw", "0")),
        "likes_received": _parse_count(raw.get("likes_raw", "0")),
        "recent_notes": raw.get("recent_notes", []),
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }


async def _deep_fetch_one(page: Page, note: dict) -> dict | None:
    """
    Navigate to a single note, extract content/comments/author.
    Returns dict with keys: note, author, comments.  None on hard failure.
    """
    try:
        await page.goto(note["url"], wait_until="networkidle", timeout=30_000)
    except Exception:
        # Fallback: try domcontentloaded
        try:
            await page.goto(note["url"], wait_until="domcontentloaded", timeout=30_000)
        except Exception:
            return None

    # Detect redirect to login/error page
    current_url = page.url
    if "login" in current_url or "error" in current_url:
        return None

    await _jitter(1.5, 3.0)

    content    = await _extract_note_content(page)
    image_urls = await _extract_note_images(page)
    comments   = await _extract_comments(page)

    # Detect soft-block / captcha: no content AND no comments → likely risk-control page
    if not content and not comments:
        print("    ⚠️  正文和评论均为空，可能遭遇风控页面，跳过标记")
        return None

    note_id = note.get("id") or note.get("note_id", "")
    enriched_note = {
        "note_id":         note_id,
        "keyword":         note.get("_keyword", ""),
        "title":           note.get("title", ""),
        "content":         content,
        "image_urls":      image_urls or note.get("image_urls", []),
        "cover_url":       note.get("cover_url", ""),
        "likes":           note.get("likes", 0),
        "collects":        note.get("collects", 0),
        "comments_count":  note.get("comments", 0),
        "published_at":    note.get("published_at", ""),
        "author_user_id":  note.get("author_user_id", ""),
        "author_nickname": note.get("author", ""),
        "author_avatar":   note.get("author_avatar", ""),
        "url":             note.get("url", ""),
        "deep_fetched_at": datetime.now().isoformat(timespec="seconds"),
    }

    # Navigate to author page
    author = None
    try:
        navigated = await _navigate_to_author(page)
        if navigated:
            await _jitter(2.0, 3.5)
            author = await _extract_author_info(page)
            # Backfill user_id if not detected
            if not author["user_id"] and note.get("author_user_id"):
                author["user_id"] = note["author_user_id"]
            if not author["nickname"] and note.get("author"):
                author["nickname"] = note["author"]
    except Exception as exc:
        print(f"    ⚠️  作者主页抓取失败（{exc}），保存已获取的正文和评论")

    return {"note": enriched_note, "author": author, "comments": comments}


async def deep_fetch_notes(
    notes: list[dict],
    keyword: str = "",
    force_refetch: bool = False,
) -> None:
    """
    Deep-fetch each note with a visible browser: navigate to each post,
    extract content/comments/author, save to database.
    Notes must be the list returned by search().
    """
    import storage as _storage  # local import to avoid circular dependency

    if not BROWSER_PROFILE.exists():
        raise FileNotFoundError("未找到登录信息，请先运行 `python cli.py login`")

    total = len(notes)
    print(
        f"\n🔍 深度抓取 {total} 篇帖子"
        f"（可见浏览器，预计 {max(1, total * 12 // 60)} 分钟）…\n"
        "   💡 可最小化浏览器窗口，继续使用电脑\n"
    )

    p = await async_playwright().start()
    ctx: BrowserContext = await p.chromium.launch_persistent_context(
        str(BROWSER_PROFILE),
        headless=False,
        user_agent=_UA,
        viewport={"width": 1280, "height": 900},
        args=["--window-position=80,80"],
    )

    try:
        # Warm up
        warmup_page: Page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await warmup_page.goto(XHS_BASE, wait_until="load", timeout=20_000)
        await _jitter(1.5, 2.5)
        await warmup_page.close()

        for i, note in enumerate(notes, 1):
            note_id = note.get("id") or note.get("note_id", "")
            title_preview = (note.get("title") or "（无标题）")[:30]
            print(f"  [{i}/{total}] {title_preview}…")

            if not force_refetch and _storage.get_note_deep_status(note_id):
                print("    ↳ 已抓取，跳过（--force-refetch 可强制重新抓取）")
                continue

            # Inject keyword for storage
            note["_keyword"] = keyword

            page: Page = await ctx.new_page()
            try:
                result = await _deep_fetch_one(page, note)
                if result:
                    _storage.upsert_note(result["note"])
                    if result.get("author") and result["author"].get("user_id"):
                        _storage.save_author(result["author"])
                    if result.get("comments"):
                        _storage.save_comments(note_id, result["comments"])
                    print(
                        f"    ✅ 正文 {len(result['note'].get('content', ''))} 字 · "
                        f"{len(result.get('comments', []))} 条评论 · "
                        f"粉丝 {result['author'].get('fans', -1) if result.get('author') else '—'}"
                    )
                else:
                    print("    ⚠️  抓取失败（可能触发风控或页面结构变化）")
            except Exception as exc:
                print(f"    ❌ 错误：{exc}")
            finally:
                await page.close()

            if i < total:
                delay = random.uniform(8.0, 15.0)
                print(f"    ⏳ 等待 {delay:.0f} 秒…")
                await asyncio.sleep(delay)

    finally:
        await ctx.close()

    print("\n✅ 深度抓取完成！\n")


# ── browse & monitor ──────────────────────────────────────────────────────────

def _fmt_count(n: int) -> str:
    """Format an integer for display: 12345 → '1.2万'."""
    if n >= 10_000:
        return f"{n / 10_000:.1f}万"
    return str(n)


async def _is_logged_in(page: Page) -> bool:
    """Return True if a logged-in user indicator is visible on the current page."""
    try:
        await page.wait_for_selector(
            ".user-wrapper, [class*='userWrapper'], "
            ".avatar-wrapper, [class*='avatarWrapper'], "
            "[class*='loginBtn']",
            timeout=3_000,
        )
        login_btn = await page.query_selector("[class*='loginBtn'], .login-btn")
        return login_btn is None
    except Exception:
        return True  # timed out waiting — assume logged in


# ── XHR response handlers ─────────────────────────────────────────────────────

async def _on_hover_card(response, storage_mod) -> None:
    """
    edith.xiaohongshu.com/api/sns/web/v1/user/hover_card
    Fires when user hovers over an author avatar — contains full profile data.
    """
    url = response.url
    m = re.search(r"target_user_id=([A-Za-z0-9]+)", url)
    if not m:
        return
    user_id = m.group(1)

    try:
        body = await response.json()
    except Exception:
        return

    data    = body.get("data") or {}
    basic   = data.get("basic_info") or {}
    interact = data.get("interact_info") or {}

    nickname = basic.get("nickname", "")
    if not nickname:
        return

    storage_mod.save_author({
        "user_id":       user_id,
        "nickname":      nickname,
        "avatar_url":    basic.get("images", ""),
        "bio":           basic.get("desc", ""),
        "fans":          _parse_count(interact.get("fans", "0")),
        "following":     _parse_count(interact.get("follows", "0")),
        "likes_received":_parse_count(interact.get("interaction", "0")),
        "recent_notes":  [],
        "fetched_at":    datetime.now().isoformat(timespec="seconds"),
    })
    print(
        f"  👤 @{nickname}"
        f"  粉丝 {interact.get('fans', '—')}"
        f"  获赞 {interact.get('interaction', '—')}"
        f"  已保存"
    )


async def _on_feed(response, keyword: str, storage_mod) -> None:
    """
    edith.xiaohongshu.com/api/sns/web/v1/feed  (or v2)
    Fires when a note detail page loads — contains full content + interact_info.
    """
    try:
        body = await response.json()
    except Exception:
        return

    data  = body.get("data") or {}
    items = data.get("items") or []
    if not items:
        return

    saved = 0
    for item in items:
        card    = item.get("note_card") or item
        note_id = str(card.get("note_id") or item.get("id") or "")
        if not note_id:
            continue

        # Full description / body text
        content = card.get("desc") or ""

        # Images
        image_urls: list[str] = []
        for img in (card.get("image_list") or []):
            url = ""
            for info in (img.get("info_list") or []):
                if info.get("image_scene") == "WB_DFT":
                    url = info.get("url", "")
                    break
            if not url:
                url = img.get("url_default") or img.get("url") or ""
            if url:
                image_urls.append(url)

        # Cover
        cover_raw = card.get("cover") or {}
        cover_url = (
            cover_raw.get("url_default") or cover_raw.get("url_pre")
            or (image_urls[0] if image_urls else "")
        )

        # Interaction counts — use _take_count to avoid int-0 falsy trap
        interact = card.get("interact_info") or {}
        likes = _take_count(
            interact, "liked_count", "like_count",
            card,     "liked_count", "like_count",
        )
        collects = _take_count(
            interact, "collected_count", "collect_count",
            card,     "collected_count",
        )
        comments_cnt = _take_count(
            interact, "comment_count", "comments_count",
            card,     "comment_count",
        )

        # Author
        user           = card.get("user") or {}
        author_user_id = user.get("user_id") or ""
        author_nick    = user.get("nickname") or user.get("nick_name") or ""
        author_avatar  = user.get("avatar") or user.get("images") or ""

        # Published date — XHS timestamps are milliseconds (13 digits)
        create_time = card.get("time") or card.get("create_time") or 0
        published_at = ""
        if create_time:
            try:
                ts = int(create_time)
                if ts > 1_000_000_000_000:  # ms → s
                    ts //= 1000
                published_at = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            except Exception:
                pass
        if not published_at:
            published_at = _parse_publish_date(card.get("corner_tag_info") or [])

        title = card.get("display_title") or card.get("title") or ""

        storage_mod.upsert_note({
            "note_id":         note_id,
            "keyword":         keyword,
            "title":           title or "（无标题）",
            "content":         content,
            "image_urls":      image_urls,
            "cover_url":       cover_url,
            "likes":           likes,
            "collects":        collects,
            "comments_count":  comments_cnt,
            "published_at":    published_at,
            "author_user_id":  author_user_id,
            "author_nickname": author_nick,
            "author_avatar":   author_avatar,
            "url":             f"{XHS_BASE}/explore/{note_id}",
            "deep_fetched_at": datetime.now().isoformat(timespec="seconds"),
        })
        # Save basic author record (INSERT OR IGNORE — never overwrites fans/bio)
        if author_user_id and author_nick:
            storage_mod.save_author_basic(author_user_id, author_nick, author_avatar)

        label = (title or content)[:28] or note_id
        print(
            f"  📄 {label}"
            f"  ❤️{_fmt_count(likes)} ⭐{_fmt_count(collects)} 💬{_fmt_count(comments_cnt)}"
            f"  已保存"
        )
        saved += 1

    return saved


async def _on_userinfo(response, storage_mod) -> None:
    """
    edith.xiaohongshu.com/api/sns/web/v1/user/userinfo (or otherinfo)
    Fires when note page loads the author's profile panel — contains fans/bio.
    """
    try:
        body = await response.json()
    except Exception:
        return

    data     = body.get("data") or {}
    basic    = data.get("basic_info") or {}
    interact = data.get("interact_info") or {}

    user_id  = data.get("user_id") or basic.get("user_id") or ""
    if not user_id:
        m = re.search(r"target_user_id=([A-Za-z0-9]+)", response.url)
        if m:
            user_id = m.group(1)
    if not user_id:
        return

    nickname = basic.get("nickname", "")
    if not nickname:
        return

    storage_mod.save_author({
        "user_id":        user_id,
        "nickname":       nickname,
        "avatar_url":     basic.get("images", "") or basic.get("avatar", ""),
        "bio":            basic.get("desc", "") or basic.get("bio", ""),
        "fans":           _parse_count(interact.get("fans") or interact.get("fans_count") or "0"),
        "following":      _parse_count(interact.get("follows") or interact.get("following_count") or "0"),
        "likes_received": _parse_count(interact.get("interaction") or "0"),
        "recent_notes":   [],
        "fetched_at":     datetime.now().isoformat(timespec="seconds"),
    })
    fans_raw = interact.get("fans") or interact.get("fans_count") or "—"
    print(f"  👤 @{nickname}  粉丝 {fans_raw}  已保存（profile）")


async def _on_comment_page(response, storage_mod) -> None:
    """
    edith.xiaohongshu.com/api/sns/web/v2/comment/page
    Fires when comment section of a note is loaded.
    """
    url = response.url
    m = re.search(r"note_id=([A-Za-z0-9]+)", url)
    if not m:
        return
    note_id = m.group(1)

    try:
        body = await response.json()
    except Exception:
        return

    data         = body.get("data") or {}
    comments_raw = data.get("comments") or []
    if not comments_raw:
        return

    def _parse_comment(raw: dict, prefix: str = "") -> dict | None:
        """Convert one raw comment/reply dict to our schema. Returns None if empty."""
        user_info   = raw.get("user_info") or {}
        create_time = raw.get("create_time") or 0
        try:
            ts = int(create_time)
            if ts > 1_000_000_000_000:
                ts //= 1000
            created_at = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        except Exception:
            created_at = str(create_time)

        content = raw.get("content") or ""
        if not content:
            return None
        return {
            "author_name":   user_info.get("nickname") or user_info.get("nick_name") or "",
            "author_avatar": user_info.get("image") or user_info.get("avatar") or "",
            "content":       f"{prefix}{content}",
            "likes":         _parse_count(raw.get("like_count") or 0),
            "created_at":    created_at,
        }

    comments: list[dict] = []
    for c in comments_raw:
        top = _parse_comment(c)
        if top:
            comments.append(top)
        # Sub-comments (replies) — prefix with "↳ " to mark as replies
        for sub in (c.get("sub_comments") or []):
            reply = _parse_comment(sub, prefix="↳ ")
            if reply:
                comments.append(reply)

    if comments:
        storage_mod.save_comments(note_id, comments)
        top_count = sum(1 for c in comments if not c["content"].startswith("↳ "))
        sub_count = len(comments) - top_count
        detail = f"{top_count} 条" + (f" + {sub_count} 条回复" if sub_count else "")
        print(f"  💬 帖子 {note_id[:16]}…  {detail}已保存")


async def _capture_page(
    page: Page,
    url: str,
    keyword: str,
    captured: set[str],
    storage_mod,
) -> None:
    """
    If `url` is a XHS note or profile page, extract content and save to DB.
    `captured` is updated in-place with the note_id / user_id to prevent duplicates.
    """
    # Note page: /explore/{note_id}
    note_m = re.search(r"/explore/([A-Za-z0-9]+)", url)
    if note_m:
        note_id = note_m.group(1)
        if note_id in captured:
            return
        captured.add(note_id)
        print(f"  📄 帖子 {note_id[:16]}…", end="  ", flush=True)

        try:
            await page.wait_for_load_state("networkidle", timeout=6_000)
        except Exception:
            pass
        await asyncio.sleep(1.5)

        # Title
        title = ""
        for sel in ("#detail-title", ".note-content .title", "h1", ".title"):
            el = await page.query_selector(sel)
            if el:
                t = (await el.inner_text()).strip()
                if t:
                    title = t
                    break

        content    = await _extract_note_content(page)
        image_urls = await _extract_note_images(page)
        comments   = await _extract_comments(page)

        storage_mod.upsert_note({
            "note_id":         note_id,
            "keyword":         keyword,
            "title":           title or "（无标题）",
            "content":         content,
            "image_urls":      image_urls,
            "cover_url":       image_urls[0] if image_urls else "",
            "likes":           0,
            "collects":        0,
            "comments_count":  len(comments),
            "published_at":    "",
            "author_user_id":  "",
            "author_nickname": "",
            "author_avatar":   "",
            "url":             f"{XHS_BASE}/explore/{note_id}",
            "deep_fetched_at": datetime.now().isoformat(timespec="seconds"),
        })
        if comments:
            storage_mod.save_comments(note_id, comments)
        print(f"已保存（正文 {len(content)} 字，{len(comments)} 条评论）")
        return

    # Profile page: /user/profile/{user_id}
    profile_m = re.search(r"/user/profile/([A-Za-z0-9_]+)", url)
    if profile_m:
        user_id = profile_m.group(1)
        if user_id in captured:
            return
        captured.add(user_id)
        print(f"  👤 用户 {user_id[:16]}…", end="  ", flush=True)

        try:
            await page.wait_for_load_state("networkidle", timeout=6_000)
        except Exception:
            pass
        await asyncio.sleep(1.5)

        author = await _extract_author_info(page)
        if not author.get("user_id"):
            author["user_id"] = user_id
        storage_mod.save_author(author)

        fans = author.get("fans", -1)
        fans_label = (
            f"{fans / 10_000:.1f}万" if fans >= 10_000
            else ("—" if fans < 0 else str(fans))
        )
        print(f"已保存（{author.get('nickname', '—')}，粉丝 {fans_label}）")


async def browse_and_monitor(keyword: str, days: int = 7) -> None:
    """
    Open a visible browser, search XHS for `keyword`, then stay open.
    While the browser is open, any note page or user profile the user
    navigates to is automatically captured and saved to the database.
    Press Ctrl+C in the terminal to stop monitoring.
    """
    import storage as _storage  # local import to avoid circular

    if not BROWSER_PROFILE.exists():
        raise FileNotFoundError("未找到登录信息，请先运行 `python cli.py login`")

    p = await async_playwright().start()
    ctx: BrowserContext = await p.chromium.launch_persistent_context(
        str(BROWSER_PROFILE),
        headless=False,
        user_agent=_UA,
        viewport={"width": 1280, "height": 900},
        args=["--window-position=20,20"],
    )

    stats = {"notes": 0, "authors": 0, "comments": 0}

    try:
        page: Page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        # ── step 1: check / wait for login ───────────────────────────────────
        await page.goto(XHS_BASE, wait_until="load", timeout=20_000)
        await _jitter(1.0, 2.0)

        if not await _is_logged_in(page):
            print("\n⚠️  未检测到登录状态，请在浏览器中完成登录（扫码或账号密码）。")
            print("   登录成功后，程序自动继续。等待最多 3 分钟…\n")
            logged = False
            for _ in range(180):            # poll every second, up to 3 min
                await asyncio.sleep(1.0)
                try:
                    if await _is_logged_in(page):
                        logged = True
                        break
                except Exception:
                    break
            if not logged:
                print("❌ 登录超时，请重试。")
                return
            print("✅ 检测到登录成功！\n")

        # ── step 2: search ────────────────────────────────────────────────────
        print(f"🔍 搜索「{keyword}」近 {days} 天热帖…")
        qs = urllib.parse.urlencode(
            {"keyword": keyword, "type": "51", "sort": "general"}
        )
        await page.goto(
            f"{XHS_BASE}/search_result?{qs}",
            wait_until="networkidle",
            timeout=30_000,
        )
        await _jitter(1.0, 2.0)
        print("✅ 搜索完成！浏览器保持打开，你可以自由浏览。\n")

        # ── step 3: XHR interception ─────────────────────────────────────────
        print("👁  XHR 监控已启动")
        print("   浏览帖子 → 自动捕获正文 + 评论 + 作者信息")
        print("   按 Ctrl+C 停止\n")

        async def _auto_hover() -> None:
            """Dispatch mouseover on author element to auto-trigger hover_card API."""
            await asyncio.sleep(2.5)
            try:
                await page.evaluate(
                    """() => {
                        const sels = [
                            '.author-wrapper',
                            '[class*="authorWrapper"]',
                            '[class*="noteAuthor"]',
                            '.note-header .author',
                        ];
                        for (const sel of sels) {
                            const el = document.querySelector(sel);
                            if (el) {
                                el.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
                                el.dispatchEvent(new MouseEvent('mouseenter', {bubbles: true}));
                                return sel;
                            }
                        }
                        return null;
                    }"""
                )
            except Exception:
                pass

        async def on_response(resp) -> None:
            if resp.status != 200:
                return
            url = resp.url
            if "edith.xiaohongshu.com" not in url:
                return
            try:
                if "hover_card" in url:
                    await _on_hover_card(resp, _storage)
                    stats["authors"] += 1
                elif "/api/sns/web/v1/feed" in url or "/api/sns/web/v2/feed" in url:
                    n = await _on_feed(resp, keyword, _storage)
                    stats["notes"] += n or 0
                    # Auto-trigger hover to capture author fans count
                    asyncio.ensure_future(_auto_hover())
                elif "comment/page" in url:
                    await _on_comment_page(resp, _storage)
                    stats["comments"] += 1
                elif "userinfo" in url or "otherinfo" in url:
                    await _on_userinfo(resp, _storage)
                    stats["authors"] += 1
            except Exception:
                pass  # never interrupt the user's browsing

        # Register on the current page
        page.on("response", on_response)

        # Also wire up any new tab the user opens
        async def on_new_page(new_page: Page) -> None:
            new_page.on("response", on_response)

        ctx.on("page", on_new_page)

        # Keep alive until browser is closed or Ctrl+C
        while True:
            await asyncio.sleep(2.0)
            try:
                if not ctx.pages:
                    break
            except Exception:
                break

    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        print(
            f"\n✅ 监控已停止"
            f"（帖子 {stats.get('notes', 0)}，"
            f"用户 {stats.get('authors', 0)}，"
            f"评论批次 {stats.get('comments', 0)}）"
            "\n   浏览器保持打开，用完后手动关闭即可。\n"
        )
