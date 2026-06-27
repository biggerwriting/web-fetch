# 设计文档：本地图片缓存

**日期**：2026-06-27  
**状态**：已审批  
**问题**：review 页面历史图片因 XHS CDN URL 时效性导致 403，无法显示

---

## 目标

用户刷小红书时，浏览器已将图片下载进 HTTP 缓存。插件借助 `PerformanceObserver` 感知"浏览器实际加载了哪些图片"，用 `fetch({cache:'force-cache'})` 从缓存读取 blob，通过消息管道送到本地服务落盘。**不重复发起 CDN 请求**；未被用户滚动到的图片直接跳过。

---

## 架构

```
MAIN world (xhs-main.js)
  ├── PerformanceObserver 观察 img 资源条目（buffered）
  ├── API 拦截时把 images[] 加入 pendingImageUrls Map
  └── 观察到已加载的图片 → fetch(force-cache) → base64 → postMessage(__xhsImgBlob)

ISOLATED world (xhs-bridge.js)
  └── __xhsImgBlob → chrome.runtime.sendMessage(IMG_BLOB)

Service Worker (service-worker.js)
  └── IMG_BLOB → POST /api/img-cache（fire-and-forget）

本地服务 (localhost:8765)
  ├── POST /api/img-cache：base64 解码 → 写 ~/.xhs/images/<hash>.<ext> → 插 image_cache 表
  ├── GET  /local-images/<filename>：StaticFiles 挂载
  └── GET  /api/review/daily：返回 captures 前，批量替换 CDN URL → /local-images/...
```

---

## 存储

### 新表 `image_cache`（加在 `storage.py`）

```sql
CREATE TABLE IF NOT EXISTS image_cache (
    url_hash       TEXT PRIMARY KEY,   -- md5(original_url)[:16]
    local_filename TEXT NOT NULL,      -- "a1b2c3d4e5f6abcd.jpg"
    original_url   TEXT NOT NULL,
    cached_at      TEXT NOT NULL
)
```

### 文件命名

`md5(original_url)[:16] + ext`

- ext 从 base64 data URL 的 MIME type 提取：`image/jpeg` → `.jpg`，`image/webp` → `.webp`，`image/png` → `.png`，其余默认 `.jpg`
- 存放路径：`~/.xhs/images/`（与 `history.db` 同目录）
- 写入幂等：文件已存在则跳过

---

## 接口

### `POST /api/img-cache`

请求体（JSON）：
```json
{
  "url":     "https://sns-img-qc.xhscdn.com/xxx.jpg?token=...",
  "note_id": "abc123",
  "data":    "data:image/jpeg;base64,/9j/4AAQ..."
}
```

处理步骤：
1. 去掉 data URL 前缀，`base64.b64decode()`
2. 计算文件名
3. 写文件（幂等）
4. `INSERT OR IGNORE` 进 `image_cache` 表
5. 返回 `{ "filename": "...", "status": "saved"|"exists" }`

### `GET /local-images/<filename>`

FastAPI `StaticFiles`，挂载目录 `~/.xhs/images/`。

---

## URL 替换逻辑（`get_daily_captures`）

```python
# 1. 收集本次返回的所有 CDN image URL
all_urls = [url for c in rows for url in (c["platform_detail"].get("images") or [])]

# 2. 批量查 image_cache
local_map = storage.lookup_image_cache(all_urls)  # {cdn_url: "/local-images/xxx.jpg"}

# 3. 替换
for capture in rows:
    imgs = capture["platform_detail"].get("images") or []
    capture["platform_detail"]["images"] = [local_map.get(u, u) for u in imgs]
```

没有本地缓存的 URL 保留原样（老数据或未命中的图），不影响现有功能。

---

## 改动文件清单

| 文件 | 类型 | 内容 |
|---|---|---|
| `extension/content/xhs-main.js` | 改 | PerformanceObserver + pendingImageUrls + postMessage(IMG_BLOB) |
| `extension/content/xhs-bridge.js` | 改 | 转发 `__xhsImgBlob` 消息 |
| `extension/background/service-worker.js` | 改 | 处理 IMG_BLOB，POST /api/img-cache |
| `web/image_cache.py` | 新建 | hash/写文件/查表工具函数 |
| `web/capture_api.py` | 改 | 新增 `/api/img-cache` 端点 |
| `web/server.py` | 改 | 挂载 StaticFiles `/local-images/` |
| `storage.py` | 改 | image_cache 表 + `save_image_cache` + `lookup_image_cache` |
| `review.html` | 不改 | 服务端透明替换，前端无感知 |

---

## 约束

- 未被用户滚动到的图片不下载（`PerformanceObserver` 被动观察）
- CORS 失败时静默跳过，CDN URL 保留作兜底
- 图片写入幂等，同一 URL 多次触发不重复写磁盘
- 与现有 30 天清理策略对齐（图片文件清理暂不在此次范围）
