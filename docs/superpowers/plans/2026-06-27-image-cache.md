# Image Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在用户浏览小红书时，通过扩展借助浏览器已有 HTTP 缓存抓取图片 blob，转存到本地，让 review 页面图片永不过期。

**Architecture:** PerformanceObserver 被动观察浏览器实际加载的图片，命中 pendingImageUrls 时用 `fetch({cache:'force-cache'})` 读浏览器缓存；blob 经 postMessage → bridge → service worker 管道送达本地服务；服务端写文件 + 记 image_cache 表；`GET /api/review/daily` 返回前透明替换 CDN URL 为 `/local-images/...`。

**Tech Stack:** Python 3.12+, FastAPI, SQLite (via storage.py), JavaScript ES2022, Chrome Extension Manifest V3

## Global Constraints

- Python 文件路径使用 `Path` 对象，不拼裸字符串
- 图片目录：`Path.home() / ".xhs" / "images"`，与 `history.db` 同目录
- 文件名规则：`md5(original_url)[:16] + ext`（ext 来自 MIME type）
- 写入幂等：文件已存在 → 跳过写磁盘，返回 `status: "exists"`
- CORS 失败、fetch 失败全部静默跳过（`.catch(() => {})`）
- 不修改 `review.html`（前端无感知，服务端透明替换）

---

## File Map

| 文件 | 操作 | 职责 |
|---|---|---|
| `storage.py` | 改 | 新增 `image_cache` 表 + `save_image_cache` + `lookup_image_cache` |
| `web/image_cache.py` | 新建 | URL → 文件名 hash，写文件，parse data URL |
| `web/capture_api.py` | 改 | 新增 `POST /api/img-cache` 端点；修改 `get_review_daily` 做 URL 替换 |
| `web/server.py` | 改 | 挂载 `StaticFiles` 到 `/local-images/` |
| `extension/content/xhs-main.js` | 改 | PerformanceObserver + pendingImageUrls + postMessage IMG_BLOB |
| `extension/content/xhs-bridge.js` | 改 | 转发 `__xhsImgBlob` 消息 |
| `extension/background/service-worker.js` | 改 | 处理 IMG_BLOB，POST `/api/img-cache` |
| `tests/test_image_cache.py` | 新建 | storage + image_cache.py + /api/img-cache + URL替换 的单元测试 |

---

### Task 1: storage.py — image_cache 表与 CRUD

**Files:**
- Modify: `storage.py`
- Test: `tests/test_image_cache.py`

**Interfaces:**
- Produces:
  - `save_image_cache(url: str, filename: str) -> None`
  - `lookup_image_cache(urls: list[str]) -> dict[str, str]`（返回 `{cdn_url: filename}`，仅已缓存的 URL 有条目）

---

- [ ] **Step 1: 创建测试文件，写 storage 相关的 3 个失败测试**

新建 `tests/test_image_cache.py`：

```python
"""Tests for image cache storage and API."""
import sys
import base64
import tempfile
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_image_cache.db"

import web.image_cache as ic
ic.IMAGES_DIR = Path(tmp_dir) / "images"


# ── Task 1: storage ───────────────────────────────────────────────────────────

def test_save_and_lookup_image_cache():
    url = "https://cdn.xhscdn.com/abc/photo.jpg?token=xxx"
    storage.save_image_cache(url, "a1b2c3d4e5f6abcd.jpg")

    result = storage.lookup_image_cache([url])
    assert result == {url: "a1b2c3d4e5f6abcd.jpg"}


def test_lookup_image_cache_unknown_url():
    result = storage.lookup_image_cache(["https://cdn.example.com/notfound.jpg"])
    assert result == {}


def test_save_image_cache_idempotent():
    url = "https://cdn.xhscdn.com/idem/photo.jpg"
    storage.save_image_cache(url, "idem1111.jpg")
    storage.save_image_cache(url, "idem1111.jpg")  # 再次调用不报错
    result = storage.lookup_image_cache([url])
    assert len(result) == 1
    assert result[url] == "idem1111.jpg"
```

- [ ] **Step 2: 运行，确认失败**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/pytest tests/test_image_cache.py::test_save_and_lookup_image_cache \
  tests/test_image_cache.py::test_lookup_image_cache_unknown_url \
  tests/test_image_cache.py::test_save_image_cache_idempotent -v
```

预期：`AttributeError: module 'storage' has no attribute 'save_image_cache'`

- [ ] **Step 3: 在 `storage.py` 末尾追加 image_cache 相关函数**

在 `storage.py` 最末尾（`bulk_delete_captures` 之后，`cleanup_old_captures` 之后）添加：

```python
# ═══════════════════════════════════════════════════════════════════════════════
# Image Cache — 本地图片缓存索引
# ═══════════════════════════════════════════════════════════════════════════════

def _init_image_cache_table() -> None:
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS image_cache (
                url_hash       TEXT PRIMARY KEY,
                local_filename TEXT NOT NULL,
                original_url   TEXT NOT NULL,
                cached_at      TEXT NOT NULL
            )
        """)


def save_image_cache(url: str, filename: str) -> None:
    """Record that `url` has been cached as `filename`. Idempotent."""
    import hashlib
    url_hash = hashlib.md5(url.encode()).hexdigest()[:16]
    _init_image_cache_table()
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO image_cache
                (url_hash, local_filename, original_url, cached_at)
            VALUES (?, ?, ?, datetime('now'))
            """,
            (url_hash, filename, url),
        )


def lookup_image_cache(urls: list[str]) -> dict[str, str]:
    """
    Given a list of CDN URLs, return {cdn_url: local_filename}
    for those that have been cached locally. Missing URLs are absent.
    """
    if not urls:
        return {}
    import hashlib
    _init_image_cache_table()
    hash_to_url = {
        hashlib.md5(u.encode()).hexdigest()[:16]: u
        for u in urls
    }
    placeholders = ",".join("?" * len(hash_to_url))
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT url_hash, local_filename FROM image_cache WHERE url_hash IN ({placeholders})",
            list(hash_to_url.keys()),
        ).fetchall()
    return {
        hash_to_url[row["url_hash"]]: row["local_filename"]
        for row in rows
        if row["url_hash"] in hash_to_url
    }
```

- [ ] **Step 4: 运行，确认通过**

```bash
.venv/bin/pytest tests/test_image_cache.py::test_save_and_lookup_image_cache \
  tests/test_image_cache.py::test_lookup_image_cache_unknown_url \
  tests/test_image_cache.py::test_save_image_cache_idempotent -v
```

预期：3 passed

- [ ] **Step 5: Commit**

```bash
git add storage.py tests/test_image_cache.py
git commit -m "feat: image_cache table and storage CRUD"
```

---

### Task 2: web/image_cache.py — 文件工具函数

**Files:**
- Create: `web/image_cache.py`
- Modify: `tests/test_image_cache.py`（追加）

**Interfaces:**
- Consumes: nothing
- Produces:
  - `IMAGES_DIR: Path`
  - `url_to_filename(url: str, mime_type: str) -> str` — 返回如 `"a1b2c3d4e5f6abcd.jpg"`
  - `parse_data_url(data_url: str) -> tuple[str, bytes]` — 返回 `(mime_type, raw_bytes)`
  - `save_image_file(filename: str, data_bytes: bytes) -> bool` — True=新写入，False=已存在跳过

---

- [ ] **Step 1: 追加测试到 `tests/test_image_cache.py`**

在文件末尾追加：

```python
# ── Task 2: web/image_cache.py ────────────────────────────────────────────────

def test_url_to_filename_jpeg():
    fn = ic.url_to_filename("https://cdn.xhscdn.com/a.jpg", "image/jpeg")
    assert fn.endswith(".jpg")
    assert len(fn) == 20  # 16 hex chars + ".jpg"


def test_url_to_filename_webp():
    fn = ic.url_to_filename("https://cdn.xhscdn.com/a.jpg", "image/webp")
    assert fn.endswith(".webp")


def test_url_to_filename_png():
    fn = ic.url_to_filename("https://cdn.xhscdn.com/a.jpg", "image/png")
    assert fn.endswith(".png")


def test_url_to_filename_unknown_mime_defaults_jpg():
    fn = ic.url_to_filename("https://cdn.xhscdn.com/a.jpg", "application/octet-stream")
    assert fn.endswith(".jpg")


def test_url_to_filename_deterministic():
    url = "https://cdn.xhscdn.com/same.jpg"
    assert ic.url_to_filename(url, "image/jpeg") == ic.url_to_filename(url, "image/jpeg")


def test_url_to_filename_different_urls_differ():
    fn1 = ic.url_to_filename("https://cdn.xhscdn.com/a.jpg", "image/jpeg")
    fn2 = ic.url_to_filename("https://cdn.xhscdn.com/b.jpg", "image/jpeg")
    assert fn1 != fn2


def test_parse_data_url():
    raw = b"fakeimagedata"
    encoded = base64.b64encode(raw).decode()
    mime, decoded = ic.parse_data_url(f"data:image/jpeg;base64,{encoded}")
    assert mime == "image/jpeg"
    assert decoded == raw


def test_save_image_file_creates_file():
    ic.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    result = ic.save_image_file("newimg.jpg", b"imagedata123")
    assert result is True
    assert (ic.IMAGES_DIR / "newimg.jpg").read_bytes() == b"imagedata123"


def test_save_image_file_idempotent():
    ic.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    ic.save_image_file("idem.jpg", b"original")
    result = ic.save_image_file("idem.jpg", b"different_data")
    assert result is False
    # original content preserved
    assert (ic.IMAGES_DIR / "idem.jpg").read_bytes() == b"original"
```

- [ ] **Step 2: 运行，确认失败**

```bash
.venv/bin/pytest tests/test_image_cache.py -k "url_to_filename or parse_data_url or save_image_file" -v
```

预期：ImportError 或 AttributeError（`web/image_cache.py` 还不存在）

- [ ] **Step 3: 新建 `web/image_cache.py`**

```python
"""
web/image_cache.py — Local image file cache utilities.

Responsibilities:
  - url_to_filename: derive deterministic filename from CDN URL + MIME type
  - parse_data_url:  split "data:mime;base64,..." into (mime, bytes)
  - save_image_file: write image bytes to IMAGES_DIR idempotently
"""

import base64
import hashlib
from pathlib import Path

IMAGES_DIR: Path = Path.home() / ".xhs" / "images"

_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg":  ".jpg",
    "image/webp": ".webp",
    "image/png":  ".png",
    "image/gif":  ".gif",
}


def url_to_filename(url: str, mime_type: str) -> str:
    """Return a deterministic local filename for a CDN image URL.

    Format: <md5(url)[:16]><ext>
    Unknown MIME types default to .jpg.
    """
    ext = _MIME_TO_EXT.get(mime_type.lower(), ".jpg")
    hash_prefix = hashlib.md5(url.encode()).hexdigest()[:16]
    return f"{hash_prefix}{ext}"


def parse_data_url(data_url: str) -> tuple[str, bytes]:
    """Split 'data:image/jpeg;base64,XXXXX' into (mime_type, raw_bytes)."""
    header, b64 = data_url.split(",", 1)
    mime_type = header.split(":")[1].split(";")[0]
    return mime_type, base64.b64decode(b64)


def save_image_file(filename: str, data_bytes: bytes) -> bool:
    """Write data_bytes to IMAGES_DIR/<filename>.

    Returns True if newly written, False if file already exists (skipped).
    """
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    target = IMAGES_DIR / filename
    if target.exists():
        return False
    target.write_bytes(data_bytes)
    return True
```

- [ ] **Step 4: 运行，确认通过**

```bash
.venv/bin/pytest tests/test_image_cache.py -k "url_to_filename or parse_data_url or save_image_file" -v
```

预期：9 passed

- [ ] **Step 5: Commit**

```bash
git add web/image_cache.py tests/test_image_cache.py
git commit -m "feat: image_cache file utility (url_to_filename, parse_data_url, save_image_file)"
```

---

### Task 3: POST /api/img-cache 端点

**Files:**
- Modify: `web/capture_api.py`
- Modify: `tests/test_image_cache.py`（追加）

**Interfaces:**
- Consumes:
  - `ic.parse_data_url(data_url) -> (mime_type, bytes)`
  - `ic.url_to_filename(url, mime_type) -> str`
  - `ic.save_image_file(filename, bytes) -> bool`
  - `storage.save_image_cache(url, filename) -> None`
- Produces: `POST /api/img-cache` → `{"filename": str, "status": "saved"|"exists"}`

---

- [ ] **Step 1: 追加测试到 `tests/test_image_cache.py`**

在文件末尾追加：

```python
# ── Task 3: POST /api/img-cache ───────────────────────────────────────────────

from fastapi.testclient import TestClient
from web.server import app

_client = TestClient(app)


def _make_img_payload(cdn_url: str, note_id: str = "n001") -> dict:
    raw = base64.b64encode(b"fakeimagebytes").decode()
    return {
        "url": cdn_url,
        "note_id": note_id,
        "data": f"data:image/jpeg;base64,{raw}",
    }


def test_post_img_cache_saved():
    payload = _make_img_payload("https://cdn.xhscdn.com/task3_new.jpg")
    resp = _client.post("/api/img-cache", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "saved"
    assert data["filename"].endswith(".jpg")


def test_post_img_cache_duplicate():
    payload = _make_img_payload("https://cdn.xhscdn.com/task3_dup.jpg")
    _client.post("/api/img-cache", json=payload)
    resp = _client.post("/api/img-cache", json=payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "exists"
```

- [ ] **Step 2: 运行，确认失败**

```bash
.venv/bin/pytest tests/test_image_cache.py::test_post_img_cache_saved \
  tests/test_image_cache.py::test_post_img_cache_duplicate -v
```

预期：404（端点不存在）

- [ ] **Step 3: 修改 `web/capture_api.py`**

在文件顶部 import 区域追加：

```python
import web.image_cache as ic
```

在 `BulkDeleteIn` model 之后、`# ── routes ──` 之前追加新 model：

```python
class ImgCacheIn(BaseModel):
    url: str
    note_id: str
    data: str   # base64 data URL: "data:image/jpeg;base64,..."
```

在所有现有路由之后（文件末尾）追加：

```python
@router.post("/img-cache")
def post_img_cache(body: ImgCacheIn) -> dict:
    """Receive a base64-encoded image blob from the extension and cache locally."""
    try:
        mime_type, raw_bytes = ic.parse_data_url(body.data)
    except Exception:
        return {"filename": "", "status": "error"}

    filename = ic.url_to_filename(body.url, mime_type)
    is_new = ic.save_image_file(filename, raw_bytes)
    storage.save_image_cache(body.url, filename)

    return {"filename": filename, "status": "saved" if is_new else "exists"}
```

- [ ] **Step 4: 运行，确认通过**

```bash
.venv/bin/pytest tests/test_image_cache.py::test_post_img_cache_saved \
  tests/test_image_cache.py::test_post_img_cache_duplicate -v
```

预期：2 passed

- [ ] **Step 5: 运行全量测试，确认无回归**

```bash
.venv/bin/pytest tests/ -v
```

预期：全部 passed

- [ ] **Step 6: Commit**

```bash
git add web/capture_api.py tests/test_image_cache.py
git commit -m "feat: POST /api/img-cache endpoint"
```

---

### Task 4: StaticFiles 挂载 + GET /api/review/daily URL 替换

**Files:**
- Modify: `web/server.py`
- Modify: `web/capture_api.py`（修改 `get_review_daily`）
- Modify: `tests/test_image_cache.py`（追加）

**Interfaces:**
- Consumes:
  - `storage.lookup_image_cache(urls) -> dict[str, str]`（返回 `{cdn_url: filename}`）
- Produces:
  - `GET /local-images/<filename>` — 静态文件服务
  - `GET /api/review/daily` 返回的 XHS capture 中 `platform_detail.images[]` 已替换为 `/local-images/...`

---

- [ ] **Step 1: 追加测试到 `tests/test_image_cache.py`**

在文件末尾追加：

```python
# ── Task 4: review/daily URL 替换 ─────────────────────────────────────────────

def test_review_daily_substitutes_cached_images():
    from datetime import date

    cdn_url = "https://cdn.xhscdn.com/subst_test.jpg"

    # 先写入一条 XHS capture（含图片 URL）
    cap_payload = {
        "url": "https://www.xiaohongshu.com/explore/subst001",
        "platform": "xhs",
        "page_type": "note",
        "title": "替换测试",
        "summary": "",
        "raw_json": {},
        "platform_data": {
            "note_id": "subst001",
            "author_name": "作者",
            "author_id": "uid_subst",
            "likes": 10,
            "collects": 5,
            "comments": 1,
            "tags": [],
            "images": [cdn_url],
            "video_url": None,
        },
    }
    _client.post("/api/captures", json=cap_payload)

    # 缓存该图片
    raw = base64.b64encode(b"imgdata").decode()
    _client.post("/api/img-cache", json={
        "url": cdn_url,
        "note_id": "subst001",
        "data": f"data:image/jpeg;base64,{raw}",
    })

    # 查询 review/daily，确认图片 URL 已被替换
    resp = _client.get("/api/review/daily", params={"date": date.today().isoformat()})
    assert resp.status_code == 200
    captures = resp.json()
    xhs_caps = [c for c in captures if "subst001" in c.get("url", "")]
    assert len(xhs_caps) == 1
    images = xhs_caps[0]["platform_detail"]["images"]
    assert len(images) == 1
    assert images[0].startswith("/local-images/")
    assert images[0].endswith(".jpg")


def test_review_daily_uncached_images_unchanged():
    from datetime import date

    cdn_url = "https://cdn.xhscdn.com/uncached_test.jpg"
    cap_payload = {
        "url": "https://www.xiaohongshu.com/explore/uncached001",
        "platform": "xhs",
        "page_type": "note",
        "title": "未缓存测试",
        "summary": "",
        "raw_json": {},
        "platform_data": {
            "note_id": "uncached001",
            "author_name": "作者",
            "author_id": "uid_unc",
            "likes": 0,
            "collects": 0,
            "comments": 0,
            "tags": [],
            "images": [cdn_url],
            "video_url": None,
        },
    }
    _client.post("/api/captures", json=cap_payload)

    # 不缓存图片，直接查询
    resp = _client.get("/api/review/daily", params={"date": date.today().isoformat()})
    captures = resp.json()
    xhs_caps = [c for c in captures if "uncached001" in c.get("url", "")]
    assert len(xhs_caps) == 1
    images = xhs_caps[0]["platform_detail"]["images"]
    assert images[0] == cdn_url  # 原 CDN URL 保留
```

- [ ] **Step 2: 运行，确认失败**

```bash
.venv/bin/pytest tests/test_image_cache.py::test_review_daily_substitutes_cached_images \
  tests/test_image_cache.py::test_review_daily_uncached_images_unchanged -v
```

预期：test_substitutes 失败（images[0] 仍是 CDN URL）；test_unchanged 通过

- [ ] **Step 3: 修改 `web/server.py`，挂载 StaticFiles**

在文件顶部 import 区域追加：

```python
from fastapi.staticfiles import StaticFiles
import web.image_cache as _ic
```

在 `app.include_router(...)` 两行之后、`_STATIC_DIR` 定义之前追加：

```python
# Serve locally cached images
_ic.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/local-images", StaticFiles(directory=str(_ic.IMAGES_DIR)), name="local-images")
```

- [ ] **Step 4: 修改 `web/capture_api.py`，替换 `get_review_daily`**

将现有的 `get_review_daily` 函数替换为：

```python
@router.get("/review/daily")
def get_review_daily(date: Optional[str] = None) -> list[dict]:
    """Return captures for a date (default: today). Also triggers cleanup.
    XHS image URLs are transparently substituted with local /local-images/ paths
    when the image has been cached.
    """
    storage.cleanup_old_captures()
    date_str = date or _date.today().isoformat()
    captures = storage.get_daily_captures(date_str)

    # Collect all CDN image URLs from XHS captures
    all_cdn_urls: list[str] = [
        url
        for c in captures
        if c.get("platform") == "xhs"
        for url in (c.get("platform_detail") or {}).get("images") or []
    ]

    if all_cdn_urls:
        # Batch lookup — {cdn_url: local_filename}
        local_map = storage.lookup_image_cache(all_cdn_urls)
        for c in captures:
            if c.get("platform") != "xhs":
                continue
            pd = c.get("platform_detail") or {}
            imgs = pd.get("images") or []
            if imgs and local_map:
                pd["images"] = [
                    f"/local-images/{local_map[u]}" if u in local_map else u
                    for u in imgs
                ]

    return captures
```

- [ ] **Step 5: 运行，确认通过**

```bash
.venv/bin/pytest tests/test_image_cache.py -v
```

预期：全部 passed

- [ ] **Step 6: 运行全量测试**

```bash
.venv/bin/pytest tests/ -v
```

预期：全部 passed

- [ ] **Step 7: Commit**

```bash
git add web/server.py web/capture_api.py tests/test_image_cache.py
git commit -m "feat: StaticFiles /local-images/ + review/daily URL substitution"
```

---

### Task 5: 扩展 — xhs-main.js（PerformanceObserver + IMG_BLOB）

**Files:**
- Modify: `extension/content/xhs-main.js`

**Interfaces:**
- Produces: `window.postMessage({ __xhsImgBlob: true, url, note_id, data: dataUrl }, '*')`

无自动化测试，靠手动验证（Task 7 末尾描述验收步骤）。

---

- [ ] **Step 1: 在 `xhs-main.js` 顶部（`XHS_API_PATTERNS` 定义之前）追加 PerformanceObserver 设置**

```js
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
```

- [ ] **Step 2: 在 `extractNotes` 函数的 `notes.push({...})` 一行之后追加入队逻辑**

找到 `notes.push({` 那行，在其之后、`}` 之前的 `seen.add(note_id);`... 实际上 `notes.push` 调用在循环体内，找到这行后紧接着追加：

```js
    notes.push({
      note_id,
      // ... 现有字段 ...
    });

    // 新增：把该笔记的图片 URL 加入待观察队列
    for (const imgUrl of images) {
      if (imgUrl) pendingImageUrls.set(imgUrl, note_id);
    }
```

具体：在 `extractNotes` 函数中，`notes.push({...})` 之后、`}` 循环闭合之前，加入：

```js
    for (const imgUrl of images) {
      if (imgUrl) pendingImageUrls.set(imgUrl, note_id);
    }
```

- [ ] **Step 3: Commit**

```bash
git add extension/content/xhs-main.js
git commit -m "feat: extension xhs-main.js PerformanceObserver image blob capture"
```

---

### Task 6: 扩展 — xhs-bridge.js + service-worker.js

**Files:**
- Modify: `extension/content/xhs-bridge.js`
- Modify: `extension/background/service-worker.js`

**Interfaces:**
- Consumes: `window.postMessage({ __xhsImgBlob: true, url, note_id, data })`
- Produces: `POST http://localhost:8765/api/img-cache` with `{url, note_id, data}`

---

- [ ] **Step 1: 修改 `xhs-bridge.js`，追加 IMG_BLOB 消息转发**

将现有的整个 `window.addEventListener('message', ...)` 监听替换为：

```js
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
});
```

- [ ] **Step 2: 修改 `service-worker.js`，追加 IMG_BLOB 处理**

在 `chrome.runtime.onMessage.addListener` 回调里，找到 `if (msg.type !== 'CAPTURE') return false;` 这行，将其替换为：

```js
  // ── Image blob from extension ─────────────────────────────────────────────
  if (msg.type === 'IMG_BLOB') {
    sendImageBlob(msg).catch(() => {});
    return false; // fire-and-forget，不 sendResponse
  }

  if (msg.type !== 'CAPTURE') return false;
```

在 `sendCapture` 函数之后追加 `sendImageBlob`：

```js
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
```

- [ ] **Step 3: Commit**

```bash
git add extension/content/xhs-bridge.js extension/background/service-worker.js
git commit -m "feat: extension bridge + service worker IMG_BLOB pipeline"
```

---

### Task 7: 端到端手动验收

**Files:** 无代码改动

---

- [ ] **Step 1: 启动本地服务**

```bash
cd /Users/tongqianwen/ExpProjects/learn/web-fetch
.venv/bin/python cli.py serve start
```

确认输出包含 `Web 服务已启动` 和端口 `8765`。

- [ ] **Step 2: 重新加载 Chrome 扩展**

1. 打开 `chrome://extensions/`
2. 找到 **Web Capture**，点击刷新按钮（循环箭头图标）
3. 确认无报错

- [ ] **Step 3: 打开小红书，触发数据采集**

1. 打开 `https://www.xiaohongshu.com`
2. 滚动首页或搜索任意关键词（如"写作"），让图片加载出来
3. 打开 Chrome DevTools → Console，确认无 JS 报错

- [ ] **Step 4: 检查 Network 面板确认无重复 CDN 请求**

1. DevTools → Network → 过滤 `xhscdn.com`
2. 触发新的 feed 加载（向下滚动）
3. 观察：已显示过的图片（在 Timing 里标注 `from disk cache`）不应再出现新请求

- [ ] **Step 5: 确认图片写入本地**

```bash
ls ~/.xhs/images/ | head -20
# 预期：出现 .jpg / .webp 文件，文件名为 16 位 hex
```

- [ ] **Step 6: 打开 review 页面，确认图片正常显示**

1. 浏览器打开 `http://localhost:8765/review`
2. 确认今日抓到的小红书卡片显示图片（不再是破图）
3. 图片 src 应为 `/local-images/xxxx.jpg`（可在 DevTools Elements 里确认）

- [ ] **Step 7: 运行全量测试，确认无回归**

```bash
.venv/bin/pytest tests/ -v
```

预期：全部 passed

- [ ] **Step 8: Commit（如有遗留未提交文件）**

```bash
git status
# 若有未提交，git add + commit
```
