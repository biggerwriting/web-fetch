# 小红书深度抓取 + 本地 Web 服务 — 设计文档

**日期：** 2026-06-17  
**项目：** xhs CLI（`/Users/tongqianwen/ExpProjects/learn/web-fetch`）  
**状态：** 已批准，待实现

---

## 1. 背景与目标

现有工具通过 XHR 拦截抓取搜索结果列表（标题、封面、点赞数），但：

- `--viral` 模式直接访问作者主页抓粉丝数时触发风控（403/空响应）
- 没有帖子正文、评论数据
- 数据只能通过静态 HTML 文件查看，无法交互查询

**本次目标：**

1. 新增 `--deep` 深度抓取模式：用可见浏览器真实点击，抓帖子正文 + 评论 + 作者主页，规避风控
2. 扩展 SQLite 数据库，存储富文本数据
3. 新增 `serve start/stop` 命令，启动本地 FastAPI Web 服务，可视化查看所有历史数据

---

## 2. 不改变的部分

- `search` 命令的 XHR 拦截逻辑（`scraper.search()`）保持不变
- `storage.py` 的 `searches` 表保持不变（向后兼容已有历史数据）
- `display.py`、`export`、`view`、`history`、`keywords` 命令不变
- 登录机制（persistent profile）不变

---

## 3. 数据模型

新增三张表，独立于现有 `searches` 表：

### 3.1 `notes` — 帖子详情

| 列 | 类型 | 说明 |
|---|---|---|
| `note_id` | TEXT PRIMARY KEY | 小红书帖子 ID |
| `keyword` | TEXT | 来源搜索词（可多词，逗号分隔） |
| `title` | TEXT | 标题 |
| `content` | TEXT | 正文全文（纯文字） |
| `image_urls` | TEXT | 图片 URL 列表（JSON array） |
| `cover_url` | TEXT | 封面图 URL |
| `likes` | INTEGER | 点赞数 |
| `collects` | INTEGER | 收藏数 |
| `comments_count` | INTEGER | 评论数 |
| `published_at` | TEXT | 发布日期（YYYY-MM-DD） |
| `author_user_id` | TEXT | 作者 ID（关联 authors 表） |
| `author_nickname` | TEXT | 作者昵称（冗余存储，避免 JOIN） |
| `author_avatar` | TEXT | 作者头像 URL（冗余存储） |
| `url` | TEXT | 原帖链接 |
| `deep_fetched_at` | TEXT | 深度抓取时间（NULL 表示未深度抓取） |

### 3.2 `authors` — 作者信息

| 列 | 类型 | 说明 |
|---|---|---|
| `user_id` | TEXT PRIMARY KEY | 小红书用户 ID |
| `nickname` | TEXT | 昵称 |
| `avatar_url` | TEXT | 头像 URL |
| `bio` | TEXT | 个人简介 |
| `fans` | INTEGER | 粉丝数（-1 表示未抓到） |
| `following` | INTEGER | 关注数 |
| `likes_received` | INTEGER | 获赞与收藏数 |
| `recent_notes` | TEXT | 主页可见帖子摘要（JSON array，含 title/cover/likes） |
| `fetched_at` | TEXT | 抓取时间 |

### 3.3 `comments` — 评论

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | 自增 ID |
| `note_id` | TEXT | 所属帖子 ID |
| `author_name` | TEXT | 评论者昵称 |
| `author_avatar` | TEXT | 评论者头像 URL |
| `content` | TEXT | 评论内容 |
| `likes` | INTEGER | 评论点赞数 |
| `created_at` | TEXT | 评论时间（原始文本，如"3天前"） |

---

## 4. 深度抓取流程

### 4.1 触发方式

```bash
python cli.py search "写作" --days 30 --deep
python cli.py search "写作" --days 30 --deep --top 5  # 只深抓前 5 条
```

`--deep` 在现有搜索完成后，对结果列表逐篇触发深度抓取。

### 4.2 浏览器策略

- **headless=False**（可见浏览器），复用现有 persistent profile（已登录）
- 每篇帖子处理完后随机等待 **8~15 秒**，模拟真人阅读节奏
- 所有操作配合随机延迟（点击前 0.5~1.5s，滚动前 1~3s）

### 4.3 单篇帖子处理步骤

```
1. 导航到帖子 URL（xiaohongshu.com/explore/{note_id}）
2. 等待正文区域渲染（等待选择器 .note-content 或 .content）
3. 抓正文：
   - 标题：.note-title 或 h1
   - 正文文字：.note-content .desc（展开"全文"按钮后）
   - 图片：页面内所有图片 URL（过滤 logo/icon 小图）
4. 滚动到评论区，等待渲染
5. 抓前 15 条顶级评论：
   - 评论者昵称、头像
   - 评论内容
   - 点赞数
   - 时间文本
6. 点击作者头像/昵称，跳转作者主页
7. 等待作者主页渲染
8. 抓作者信息：
   - 昵称、头像、简介
   - 粉丝数、关注数、获赞收藏数
   - 当前可见帖子摘要（不滚动加载，约 6~12 条）
9. 将数据写入 notes / authors / comments 三张表
```

### 4.4 去重策略

- 若 `notes.note_id` 已存在且 `deep_fetched_at` 不为 NULL，跳过（不重复抓）
- `authors` 同理，若 `user_id` 已存在且 `fetched_at` 在 7 天内，跳过
- 可用 `--force-refetch` flag 强制重新抓取

---

## 5. 新增 CLI 命令

### 5.1 `search --deep`

在现有 `search` 命令上新增：

```python
deep: bool = typer.Option(False, "--deep", help="深度抓取：正文+评论+作者主页（较慢）")
force_refetch: bool = typer.Option(False, "--force-refetch", help="强制重抓已有数据")
```

### 5.2 `serve start/stop`

```bash
python cli.py serve start [--port 8765] [--no-open]   # 后台启动，默认端口 8765
python cli.py serve stop                               # 停止服务
```

- `start`：将 FastAPI 应用以子进程方式启动，PID 写入 `~/.xhs/server.pid`，默认打开浏览器
- `stop`：读取 PID 文件，kill 进程，删除 PID 文件

---

## 6. Web 服务

### 6.1 文件结构

```
web/
├── server.py          FastAPI 应用入口
├── api.py             JSON 接口（3 个端点）
└── static/
    └── index.html     单文件前端（HTML + 内联 CSS/JS）
```

### 6.2 API 接口

```
GET /api/keywords
返回：[{keyword, note_count, last_searched_at}, ...]

GET /api/notes?keyword=写作
返回：[{note_id, title, cover_url, likes, collects, comments_count,
        published_at, author_nickname, author_user_id, deep_fetched_at}, ...]

GET /api/note/{note_id}
返回：{
  note: {note_id, title, content, image_urls, likes, ...},
  author: {user_id, nickname, bio, fans, recent_notes, ...},
  comments: [{author_name, content, likes, created_at}, ...]
}
```

### 6.3 前端页面结构

**首页（`/`）**

- 关键词卡片网格
- 每张卡片：关键词名 + 帖子数 + 最近搜索时间
- 点击进入该词的帖子列表

**帖子列表页**

- 卡片网格（每张：封面图 + 标题 + 赞/藏/评 + 作者昵称 + 日期）
- 深度抓取过的帖子卡片有"已详情"标记
- 点击卡片 → 右侧滑出详情抽屉（不跳转）

**详情抽屉**

- 上方：帖子图片轮播 + 正文全文
- 中间：作者信息块（头像 + 昵称 + 简介 + 粉丝数 + 主页帖子缩略列表）
- 下方：评论列表（最多 15 条）
- 右上角：「在小红书查看」外链按钮

### 6.4 技术栈

- 后端：**FastAPI** + **uvicorn**（已在 requirements.txt 中添加）
- 前端：纯 HTML5 + CSS3 + 原生 JS（无框架，无构建步骤）
- 暗色主题，与现有 HTML 导出风格一致

---

## 7. 文件变更清单

| 文件 | 变更类型 | 说明 |
|---|---|---|
| `storage.py` | 修改 | 新增 `notes` / `authors` / `comments` 三张表的 CRUD 函数 |
| `scraper.py` | 修改 | 新增 `deep_fetch_note()` 函数（单篇帖子深度抓取） |
| `cli.py` | 修改 | `search` 命令加 `--deep`/`--force-refetch`；新增 `serve` 命令 |
| `web/server.py` | 新增 | FastAPI 应用，静态文件服务 |
| `web/api.py` | 新增 | 三个 JSON 接口实现 |
| `web/static/index.html` | 新增 | 单文件前端（HTML + CSS + JS） |
| `requirements.txt` | 修改 | 新增 `fastapi`、`uvicorn` |

---

## 8. 风险与约束

| 风险 | 缓解措施 |
|---|---|
| 深度抓取仍触发风控 | headless=False + 随机长延迟（8~15s）；首次发现 403/跳转登录页时自动停止并提示 |
| 帖子 DOM 结构变化 | 选择器使用多个候选（fallback chain），抓不到正文时存空字符串不报错 |
| 图片 URL 有时效性 | 只存 URL，不下载图片；展示时直接加载（失效则显示占位图） |
| 长时间运行内存泄漏 | 每篇帖子处理完后关闭 page，复用同一 BrowserContext |

---

## 9. 成功验收标准

1. `search "写作" --days 30 --deep --top 3` 能完整抓取 3 篇帖子的正文、≤15 条评论、作者信息，写入数据库
2. `serve start` 启动后，浏览器打开 `http://localhost:8765`，能看到关键词列表
3. 点击关键词 → 看到帖子卡片列表（封面图加载正常）
4. 点击已深度抓取的帖子 → 右侧抽屉展示正文、作者信息、评论
5. `serve stop` 能正常停止进程
