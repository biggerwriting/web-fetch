# 浏览器被动采集系统 — 设计文档

**日期**：2026-06-19  
**项目**：web-fetch（扩展现有 FastAPI + SQLite 项目）  
**状态**：已审批，待实现

---

## 1. 背景与目标

现有 Playwright 爬虫因自动化行为被小红书反爬系统检测并警告，存在封号风险。  
本系统改为**被动采集模式**：通过 Chrome 扩展，在用户自然浏览时静默采集网页内容，存入本地数据库，配合每日回顾 UI 管理内容。

**核心目标：**
- 用户正常浏览时自动保存所有访问页面
- 小红书、知乎、微博、微信公众号结构化存储
- 本地 FastAPI 服务 + SQLite 数据库（复用现有基础设施）
- 每日回顾页面：查看今日采集、标星保留、删除无用内容

**为何不再被检测：**  
浏览器扩展的 API 拦截完全发生在本地浏览器内部，平台服务器看到的是正常的真实人类浏览行为。不存在无头浏览器指纹、程序化点击、批量请求等问题。

---

## 2. 整体架构

```
Chrome 浏览器
├── Background Service Worker
│   ├── chrome.webRequest 监听器（XHS / 知乎 / 微博）
│   ├── 离线缓冲：chrome.storage.local（最多 500 条）
│   └── 自动同步：FastAPI 恢复后批量 POST
│
├── Content Scripts
│   ├── 公众号专用脚本（mp.weixin.qq.com）
│   └── 通用网页脚本（其他所有域名）
│
└── Popup（状态指示器：连接状态、今日采集数）

         ↓ POST /api/captures（本地 HTTP）

本地 FastAPI 服务（复用现有）
├── POST /api/captures          接收扩展数据
├── GET  /api/review/daily      每日回顾列表
├── GET  /api/review/history    历史日期查询
├── PATCH /api/captures/{id}    标星 / 取消标星
├── DELETE /api/captures/{id}   软删除
└── POST /api/captures/bulk-delete  批量删除

         ↓

SQLite（~/.xhs/history.db，扩展现有）
├── captures（主表）
├── xhs_notes
├── zhihu_items
├── weibo_posts
├── wechat_articles
└── web_pages
```

---

## 3. Chrome 扩展结构

```
extension/
├── manifest.json          Manifest V3
├── background/
│   └── service-worker.js  API 拦截 + 离线缓冲 + 同步
├── content/
│   ├── wechat.js          公众号 DOM 解析
│   └── generic.js         通用网页 DOM 解析
├── popup/
│   ├── popup.html
│   └── popup.js
└── icons/
    └── icon-*.png
```

**manifest.json 关键权限：**
```json
{
  "permissions": ["webRequest", "storage", "tabs", "activeTab"],
  "host_permissions": [
    "*://*.xiaohongshu.com/*",
    "*://*.zhihu.com/*",
    "*://weibo.com/*",
    "*://mp.weixin.qq.com/*",
    "*://*/*"
  ]
}
```

---

## 4. 平台拦截策略

### 4.1 小红书（API 拦截）

| 场景 | 拦截端点 |
|------|---------|
| 搜索结果页 | `edith.xiaohongshu.com/api/sns/web/v1/search/notes` |
| 笔记详情页 | `edith.xiaohongshu.com/api/sns/web/v4/note/*` |
| 首页 Feed | `edith.xiaohongshu.com/api/sns/web/v1/homefeed` |

### 4.2 知乎（API 拦截）

| 场景 | 拦截端点 |
|------|---------|
| 回答 | `www.zhihu.com/api/v4/answers/*` |
| 专栏文章 | `www.zhihu.com/api/v4/articles/*` |
| 问题 | `www.zhihu.com/api/v4/questions/*` |

### 4.3 微博（API 拦截）

| 场景 | 拦截端点 |
|------|---------|
| 单条微博 | `weibo.com/ajax/statuses/show` |
| 首页 Feed | `weibo.com/ajax/feed/friendstimeline` |

### 4.4 微信公众号（DOM 解析）

- 匹配域名：`mp.weixin.qq.com/s/*`
- 服务端渲染，页面加载完成后直接读取 DOM
- 提取：标题、公众号名称、作者、正文 HTML、发布时间、阅读数/点赞数

### 4.5 通用网页（DOM 解析）

- 匹配：所有其他域名
- 提取：`<title>`、`og:description`、`og:image`、正文前 2000 字

---

## 5. 数据模型

### captures（主表）

```sql
CREATE TABLE captures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT    NOT NULL,
    platform    TEXT    NOT NULL,  -- xhs / zhihu / weibo / wechat / web
    page_type   TEXT,              -- note / answer / article / post / page
    title       TEXT,
    summary     TEXT,
    captured_at TEXT    NOT NULL,
    is_starred  INTEGER DEFAULT 0,
    is_deleted  INTEGER DEFAULT 0,
    raw_json    TEXT,
    UNIQUE(url, platform)          -- 去重：同一页面不重复存储
);
```

### xhs_notes

```sql
CREATE TABLE xhs_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id  INTEGER REFERENCES captures(id),
    note_id     TEXT,
    author_name TEXT,
    author_id   TEXT,
    likes       INTEGER DEFAULT 0,
    collects    INTEGER DEFAULT 0,
    comments    INTEGER DEFAULT 0,
    tags        TEXT,              -- JSON array
    images      TEXT,              -- JSON array of URLs
    video_url   TEXT
);
```

### zhihu_items

```sql
CREATE TABLE zhihu_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id     INTEGER REFERENCES captures(id),
    item_type      TEXT,           -- answer / article / question
    author         TEXT,
    question_title TEXT,
    content_brief  TEXT,
    likes          INTEGER DEFAULT 0,
    comments       INTEGER DEFAULT 0,
    topics         TEXT            -- JSON array
);
```

### weibo_posts

```sql
CREATE TABLE weibo_posts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id  INTEGER REFERENCES captures(id),
    weibo_id    TEXT,
    author      TEXT,
    content     TEXT,
    images      TEXT,              -- JSON array
    likes       INTEGER DEFAULT 0,
    reposts     INTEGER DEFAULT 0,
    comments    INTEGER DEFAULT 0
);
```

### wechat_articles

```sql
CREATE TABLE wechat_articles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id   INTEGER REFERENCES captures(id),
    account_name TEXT,
    author       TEXT,
    content_html TEXT,
    read_count   INTEGER DEFAULT 0,
    like_count   INTEGER DEFAULT 0,
    publish_time TEXT
);
```

### web_pages

```sql
CREATE TABLE web_pages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id  INTEGER REFERENCES captures(id),
    og_image    TEXT,
    main_text   TEXT               -- 截断到 2000 字
);
```

---

## 6. API 接口

### POST /api/captures
接收扩展上报的采集数据。

**请求体：**
```json
{
  "url": "https://...",
  "platform": "xhs",
  "page_type": "note",
  "title": "...",
  "summary": "...",
  "raw_json": { ... },
  "platform_data": { ... }
}
```

**响应：** `{"id": 123, "status": "saved"}` 或 `{"status": "duplicate"}`

### GET /api/review/daily?date=2026-06-19
返回指定日期的采集列表，默认今天，按平台分组。

### GET /api/review/history
返回有采集记录的日期列表（用于日期选择器）。

### PATCH /api/captures/{id}
```json
{"is_starred": true}
```

### DELETE /api/captures/{id}
软删除（`is_deleted=1`）。

### POST /api/captures/bulk-delete
```json
{"ids": [1, 2, 3]}
```

### POST /api/captures/batch
离线缓冲恢复时批量上报，单次最多 50 条。

**请求体：**
```json
{
  "items": [ { ...同 POST /api/captures 格式... } ]
}
```

**响应：** `{"saved": 48, "duplicates": 2}`

---

## 7. 每日回顾 UI

**路由：** `/review`（扩展现有 `web/` 目录）

**页面功能：**
- 顶部：日期选择器 + 今日采集总数
- 平台 Tab 过滤：全部 / 小红书 / 知乎 / 微博 / 公众号 / 其他
- 内容卡片：标题、来源、时间、核心指标（点赞/阅读数）、标签
- 操作：⭐ 标星、🗑 删除（软删除 + 3 秒撤销）
- 底部：「清除今日未标星内容」批量操作

**数据保留策略：**
- 未标星记录：保留 30 天，自动删除
- 标星内容：永久保留
- 软删除记录：7 天后物理删除

**清理触发时机：** FastAPI 启动时执行一次清理，调用 `GET /api/review/daily` 时也触发一次（惰性清理，无需定时任务）。

---

## 8. 离线缓冲机制

- 存储：`chrome.storage.local`，key `offline_queue`，最多 500 条
- 触发同步：扩展启动时、Service Worker 被唤醒时
- 批量上报：每次最多 50 条，POST `/api/captures/batch`
- 超出 500 条时丢弃最旧的记录并在 Popup 中提示

---

## 9. 文件变更范围

### 新增
```
extension/                    Chrome 扩展（全新目录）
├── manifest.json
├── background/service-worker.js
├── content/wechat.js
├── content/generic.js
└── popup/popup.html + popup.js

web/review.html               每日回顾页面
web/review.js
```

### 修改
```
storage.py       新增 6 张表的建表逻辑 + captures CRUD
cli.py / web/    新增 /review 路由入口链接
```

### 不变
```
scraper.py       现有 Playwright 爬虫保持原样（可并行使用）
现有 searches 表  不受影响
```

---

## 10. 不在本次范围内

- 移动端 / Safari 支持
- 云同步 / 多设备
- AI 自动摘要 / 分类
- 全文搜索（可作后续迭代）
