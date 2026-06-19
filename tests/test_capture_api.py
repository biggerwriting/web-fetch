"""Tests for capture API endpoints."""
import sys
import tempfile
from pathlib import Path

tmp_dir = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).parent.parent))
import storage
storage.DB_PATH = Path(tmp_dir) / "test_capture_api.db"

from fastapi.testclient import TestClient
from web.server import app

client = TestClient(app)

XHS_PAYLOAD = {
    "url": "https://www.xiaohongshu.com/explore/apitest001",
    "platform": "xhs",
    "page_type": "note",
    "title": "API测试笔记",
    "summary": "测试摘要",
    "raw_json": {"note_id": "apitest001"},
    "platform_data": {
        "note_id": "apitest001",
        "author_name": "测试作者",
        "author_id": "uid_api",
        "likes": 1000,
        "collects": 500,
        "comments": 30,
        "tags": ["测试"],
        "images": ["https://img.example.com/1.jpg"],
        "video_url": None,
    },
}

WEB_PAYLOAD = {
    "url": "https://mp.weixin.qq.com/s/webapitest",
    "platform": "web",
    "page_type": "page",
    "title": "公众号测试",
    "summary": "摘要",
    "raw_json": {},
    "platform_data": {"og_image": "", "main_text": "正文"},
}


def test_post_capture_saved():
    resp = client.post("/api/captures", json=XHS_PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "saved"
    assert isinstance(data["id"], int)


def test_post_capture_duplicate():
    client.post("/api/captures", json=XHS_PAYLOAD)  # already saved above
    resp = client.post("/api/captures", json=XHS_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "duplicate"


def test_post_capture_web_page():
    resp = client.post("/api/captures", json=WEB_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "saved"


def test_get_review_daily():
    from datetime import date
    resp = client.get("/api/review/daily", params={"date": date.today().isoformat()})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1


def test_get_review_history():
    resp = client.get("/api/review/history")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    from datetime import date
    assert date.today().isoformat() in data


def test_patch_capture_star():
    resp = client.post("/api/captures", json={
        **WEB_PAYLOAD, "url": "https://example.com/star-api-test",
    })
    capture_id = resp.json()["id"]
    patch_resp = client.patch(f"/api/captures/{capture_id}", json={"is_starred": True})
    assert patch_resp.status_code == 200
    assert patch_resp.json() == {"ok": True}


def test_delete_capture():
    resp = client.post("/api/captures", json={
        **WEB_PAYLOAD, "url": "https://example.com/delete-api-test",
    })
    capture_id = resp.json()["id"]
    del_resp = client.delete(f"/api/captures/{capture_id}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"ok": True}


def test_batch_save():
    items = [
        {**WEB_PAYLOAD, "url": f"https://example.com/batch-api-{i}"}
        for i in range(3)
    ]
    resp = client.post("/api/captures/batch", json={"items": items})
    assert resp.status_code == 200
    data = resp.json()
    assert data["saved"] == 3
    assert data["duplicates"] == 0


def test_bulk_delete():
    ids = []
    for i in range(2):
        r = client.post("/api/captures", json={
            **WEB_PAYLOAD, "url": f"https://example.com/bulk-del-{i}",
        })
        ids.append(r.json()["id"])
    resp = client.post("/api/captures/bulk-delete", json={"ids": ids})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
