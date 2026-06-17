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
    """Convert '2.3万' / '1.1亿' / '1873' → int."""
    s = str(raw).strip()
    if not s or s in {"0", "—", "-", ""}:
        return 0
    try:
        if "亿" in s:
            return int(float(s.replace("亿", "")) * 1_0000_0000)
        if "万" in s:
            return int(float(s.replace("万", "")) * 10_000)
        return int(s)
    except (ValueError, AttributeError):
        return 0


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

        # Interaction counts
        interact: dict = card.get("interact_info") or {}
        likes    = _parse_count(interact.get("liked_count", 0))
        collects = _parse_count(interact.get("collected_count", 0))
        comments = _parse_count(interact.get("comment_count", 0))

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
