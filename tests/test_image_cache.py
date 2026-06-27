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
