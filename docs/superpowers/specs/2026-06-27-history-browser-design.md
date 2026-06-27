# 设计文档：浏览历史记录系统

**日期**：2026-06-27  
**状态**：已审批

---

## 目标

在现有系统上叠加一套「浏览历史」功能：用户正常刷小红书时，插件被动采集帖子全文、评论、作者主页信息，存入本地数据库；新页面 `/history` 提供日期筛选、关键词搜索、横向列表浏览、Modal 详情查看。

不破坏现有 `/review`、`/` 页面及其数据。

---

## 架构

### 新增 XHS API 拦截（xhs-main.js）

| 用户行为 | 拦截 URL pattern | 提取内容 | 消息类型 |
|---|---|---|---|
| 打开帖子详情 | `/api/sns/web/v1/feed` | 全文 desc、图片列表、互动数 | `__xhsNoteDetail` |
| 滚动评论区 | `/api/sns/web/v2/comment/page` | 评论列表 | `__xhsComments` |
| 访问作者主页 | `/api/sns/web/v1/user/otherinfo` | 粉丝、简介、头像 | `__xhsProfile` |
| 主页帖子滚动 | `/api/sns/web/v2/user/posted` | 该作者的帖子列表 | `__xhsUserPosts` |

消息均通过 postMessage → xhs-bridge.js → chrome.runtime → service-worker → localhost 管道传输。

### 新增 DB 表

**`xhs_note_details`**（帖子详情，UPSERT）
```sql
CREATE TABLE IF NOT EXISTS xhs_note_details (
    note_id        TEXT PRIMARY KEY,
    title          TEXT NOT NULL DEFAULT '',
    full_content   TEXT NOT NULL DEFAULT '',
    images         TEXT NOT NULL DEFAULT '[]',
    video_url      TEXT,
    author_id      TEXT NOT NULL DEFAULT '',
    author_name    TEXT NOT NULL DEFAULT '',
    likes          INTEGER NOT NULL DEFAULT 0,
    collects       INTEGER NOT NULL DEFAULT 0,
    comments_count INTEGER NOT NULL DEFAULT 0,
    tags           TEXT NOT NULL DEFAULT '[]',
    captured_at    TEXT NOT NULL,
    source_url     TEXT NOT NULL DEFAULT ''
)
```

**`xhs_note_comments`**（评论，DELETE+INSERT 刷新）
```sql
CREATE TABLE IF NOT EXISTS xhs_note_comments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id      TEXT NOT NULL,
    author_name  TEXT NOT NULL DEFAULT '',
    author_avatar TEXT NOT NULL DEFAULT '',
    content      TEXT NOT NULL DEFAULT '',
    likes        INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT '',
    captured_at  TEXT NOT NULL
)
```

**`xhs_profiles`**（作者主页，UPSERT）
```sql
CREATE TABLE IF NOT EXISTS xhs_profiles (
    user_id     TEXT PRIMARY KEY,
    nickname    TEXT NOT NULL DEFAULT '',
    avatar_url  TEXT NOT NULL DEFAULT '',
    bio         TEXT NOT NULL DEFAULT '',
    fans        INTEGER NOT NULL DEFAULT 0,
    following   INTEGER NOT NULL DEFAULT 0,
    posts       TEXT NOT NULL DEFAULT '[]',
    captured_at TEXT NOT NULL
)
```

---

## 新增 API 端点（web/history_api.py）

```
POST /api/history/note-detail      → 存 xhs_note_details
POST /api/history/comments         → 存 xhs_note_comments
POST /api/history/profile          → 存 xhs_profiles（含 posts JSON）

GET  /api/history/notes            → 查询帖子列表
                                     ?q=关键词&date=YYYY-MM-DD&limit=50&offset=0
GET  /api/history/note/<note_id>   → 帖子详情 + 评论
GET  /api/history/profiles         → 已捕获的作者列表
GET  /api/history/profile/<user_id>→ 作者信息 + 其帖子
```

`GET /api/history/notes` 搜索范围：`title` + `full_content` + `author_name`，SQLite `LIKE` 搜索。

---

## 前端页面（history.html）

### 布局

```
┌──────────────────────────────────────────────────────┐
│ 📖 浏览历史  [🔍 搜索标题/内容/作者] [日期▼] [帖子|主页] │
├──────────────────────────────────────────────────────┤
│ [缩略图 80×80]  标题（最多2行）                       │
│                 👤 作者 · ❤️ 1.2万 · ⭐ 3456 · 💬 89 │
│                 🏷️ 标签 · 📅 2026-06-27 14:30         │
├──────────────────────────────────────────────────────┤
│ [缩略图]        标题 ...                              │
└──────────────────────────────────────────────────────┘
```

点击任意行 → Modal 弹出：

```
┌─────────────────────────────────────────┐
│ [✕]                                     │
│ ← [img] [img] [img] →   图片轮播        │
│                                         │
│ 标题                                    │
│ 👤 作者 · ❤️ · ⭐ · 💬 · 标签          │
│ ─────────────────────                   │
│ 正文全文...                             │
│ ─────────────────────                   │
│ 💬 评论 (N条)                           │
│ 👤 评论者: 内容  ❤️ N                  │
│ ...                                     │
└─────────────────────────────────────────┘
```

### Tab 切换

- **帖子** tab：按 captured_at 倒序，支持搜索 + 日期筛选
- **主页** tab：已访问过的作者列表（头像 + 昵称 + 粉丝数 + 帖子数），点击展开该作者帖子 Modal

---

## 文件改动清单

| 文件 | 操作 | 内容 |
|---|---|---|
| `extension/content/xhs-main.js` | 改 | 新增 4 个 URL pattern + 4 个提取函数 |
| `extension/content/xhs-bridge.js` | 改 | 新增 4 个消息类型转发 |
| `extension/background/service-worker.js` | 改 | 新增 4 个消息处理 + POST 函数 |
| `storage.py` | 改 | 新增 3 表 + 9 个 CRUD 函数 |
| `web/history_api.py` | 新建 | 7 个端点 |
| `web/server.py` | 改 | 注册 history_api router + `/history` 路由 |
| `web/static/history.html` | 新建 | 完整前端页面 |
| `tests/test_history_api.py` | 新建 | 存储 + API 测试 |

---

## 约束

- 评论采用 DELETE + INSERT 策略（每次刷新评论覆盖旧数据，避免重复）
- 帖子详情 UPSERT（同一 note_id 以最新数据覆盖）
- 作者信息 UPSERT（同一 user_id 以最新数据覆盖）
- API path 名称来自对 XHS 行为的推断，上线后可能需按实际抓包调整
- 图片 URL 复用现有 image_cache 管道（PerformanceObserver → /api/img-cache）
- 所有 fetch/postMessage 错误均静默跳过
