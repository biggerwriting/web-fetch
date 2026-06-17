# xhs — 小红书热点搜索 CLI

搜索关键词，找出近 N 天点赞最多的帖子，一条命令搞定。支持终端表格和带封面图的 HTML 两种查看方式。

**零 token 消耗** — 纯 Playwright 爬虫 + Rich 终端渲染，不调用任何 AI API。

---

## 安装

```bash
# 1. 创建虚拟环境并安装依赖
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. 安装 Playwright 浏览器（只需一次，约 150MB）
.venv/bin/playwright install chromium
```

---

## 快速开始

```bash
# 第一步：登录（只需做一次）
.venv/bin/python cli.py login

# 第二步：搜索
.venv/bin/python cli.py search "写作" --days 30

# 第三步：导出带图 HTML 在浏览器查看
.venv/bin/python cli.py export "写作"
```

---

## 命令详解

### `login` — 登录（只需做一次）

```bash
.venv/bin/python cli.py login
```

会弹出真实的 Chrome 窗口，扫码或账号密码登录小红书。  
登录成功后回到终端按 **Enter**，Cookie 自动保存到 `~/.xhs/cookies.json`，后续不用再登录。

---

### `search` — 搜索热门帖子

```bash
# 最简用法：近 7 天，Top 10
.venv/bin/python cli.py search "写作"

# 扩大日期范围（推荐 30 天，热门帖子通常不是最新的）
.venv/bin/python cli.py search "写作" --days 30

# 改变返回数量
.venv/bin/python cli.py search "写作" --days 30 --top 20

# 搜完直接在浏览器打开带图 HTML
.venv/bin/python cli.py search "写作" --days 30 --html

# 只看结果，不保存历史
.venv/bin/python cli.py search "写作" --no-save
```

**终端输出示例：**

```
 #   ❤️ 赞   ⭐收藏  💬评论    日期        作者            标题
 1   6950    8511     5     2026-06-09  @凌凌疯狂码字   截图为证，这姐妹真是写小说思维的神
 2   6084     711   161     2026-05-27  @预知雨          （无标题）
 3   4995    5501   201     2026-06-04  @你的备忘鹿      不早说！看懂这个写作逻辑…
```

> 支持超链接的终端里，标题可直接点击跳到原帖。

**参数说明：**

| 参数 | 默认 | 说明 |
|------|------|------|
| `--days` / `-d` | 7 | 只看最近 N 天内发布的帖子（推荐用 30） |
| `--top` / `-n` | 10 | 返回点赞最多的前 N 条（最多 50） |
| `--html` | 关闭 | 搜完自动生成 HTML 并在浏览器打开 |
| `--save` / `--no-save` | 开启 | 是否将结果保存到本地历史 |

---

### `export` — 导出 HTML（带封面图）

把最近一次搜索结果导出为卡片式 HTML，在浏览器中查看封面图、点赞/收藏/评论数、发布日期。

```bash
# 导出并自动在浏览器打开
.venv/bin/python cli.py export "写作"

# 指定输出路径
.venv/bin/python cli.py export "写作" --out ~/Desktop/写作热点.html

# 只生成文件，不打开浏览器
.venv/bin/python cli.py export "写作" --no-open
```

**HTML 每张卡片包含：**
- 📸 封面图（点击跳转原帖）
- 标题
- ❤️ 点赞 / ⭐ 收藏 / 💬 评论数
- 作者 + 发布日期
- 暗色主题，鼠标悬停有浮起效果

**参数说明：**

| 参数 | 默认 | 说明 |
|------|------|------|
| `--out` / `-o` | 当前目录 | 输出文件路径 |
| `--no-open` | 关闭 | 只生成文件，不打开浏览器 |

---

### `view` — 交互式数据表（推荐查看方式）

生成可排序、可搜索的 HTML 数据表，带封面缩略图和大图预览：

```bash
# 在浏览器中打开数据表
.venv/bin/python cli.py view "写作"

# 指定输出路径
.venv/bin/python cli.py view "写作" --out ~/Desktop/写作数据表.html

# 只生成文件，不打开浏览器
.venv/bin/python cli.py view "写作" --no-open
```

**功能特性：**

| 功能 | 说明 |
|------|------|
| 封面缩略图 | 鼠标悬停可见，点击弹出大图 |
| 多图浏览 | 弹出框内左右箭头或键盘 ← → 切换多张图片 |
| 列排序 | 点击列标题升/降序排列（赞/收藏/评论/爆款系数/日期…） |
| 实时搜索 | 顶部搜索框过滤标题和作者 |
| 爆款数据 | 若用 `--viral` 搜索过，自动显示粉丝数和爆款系数列 |

> 💡 内容摘要（帖子正文）需登录后点击标题链接在小红书内查看，搜索接口不返回正文文字。

---

### `keywords` — 查看搜索过的所有关键词

忘记搜过哪些词？这条命令列出全部，并显示搜索次数和最近时间：

```bash
.venv/bin/python cli.py keywords
```

**输出示例：**

```
关键词       搜索次数   最近搜索时间
──────────────────────────────────────
写作              3   2026-06-17T16:34:00
减肥              1   2026-06-15T10:20:00
共 2 个关键词
```

---

### `history` — 查看历史趋势

每次 `search` 的结果自动存入 `~/.xhs/history.db`，可以对比不同时间的热点变化。

```bash
# 查看「写作」最近 5 次搜索记录（默认）
.venv/bin/python cli.py history "写作"

# 查看最近 10 次
.venv/bin/python cli.py history "写作" --limit 10
```

**参数说明：**

| 参数 | 默认 | 说明 |
|------|------|------|
| `--limit` / `-n` | 5 | 显示最近 N 次记录 |

---

## 所有命令一览

| 命令 | 作用 |
|------|------|
| `login` | 打开浏览器登录，保存 Cookie |
| `search "关键词"` | 搜索热门帖子，显示在终端 |
| `search "关键词" --html` | 搜索 + 自动导出卡片式 HTML |
| `search "关键词" --viral` | 低粉爆款模式，抓粉丝数计算爆款系数 |
| `view "关键词"` | **交互式数据表**，排序/搜索/封面缩略图/大图预览 |
| `export "关键词"` | 把最近一次搜索结果导出为卡片式 HTML |
| `keywords` | 列出所有搜索过的关键词及次数 |
| `history "关键词"` | 查看该关键词的历史搜索记录 |
| `search "关键词" --deep` | 深度模式：抓取帖子正文、评论、作者主页 |
| `serve start` | 启动本地 Web 服务（默认端口 8765） |
| `serve stop` | 停止 Web 服务 |

---

## 深度抓取（`--deep` 模式）

```bash
# 搜索 + 深度抓取正文/评论/作者（较慢，每篇帖子间隔 8~15 秒）
.venv/bin/python cli.py search "写作" --days 30 --deep

# 强制重新抓取已有数据
.venv/bin/python cli.py search "写作" --days 30 --deep --force-refetch
```

深度抓取会打开可见浏览器窗口（用于规避风控），可最小化后继续使用电脑。
抓取结果保存到 `~/.xhs/history.db`（`notes` / `authors` / `comments` 三张表）。

## 本地 Web 服务

```bash
# 启动（默认端口 8765，自动打开浏览器）
.venv/bin/python cli.py serve start

# 指定端口，不自动打开浏览器
.venv/bin/python cli.py serve start --port 9000 --no-open

# 停止
.venv/bin/python cli.py serve stop
```

Web 服务在后台运行，提供：
- **首页**：所有搜索过的关键词卡片
- **帖子列表**：点击关键词查看热帖，带封面图和数据
- **详情抽屉**：点击已深度抓取的帖子，展开正文、作者信息、评论

---

## 常见问题

| 问题 | 解决方法 |
|------|----------|
| 搜索结果为空 | 换 `--days 30` 或 `--days 60`，热门帖子通常不是最新的 |
| Cookie 失效报错 | 重新运行 `python cli.py login` |
| 封面图不显示 | 图片 URL 有时效性，尽快查看；或重新 `search` 刷新数据 |
| 标题显示"（无标题）" | 该帖子未设置标题，属正常现象 |

---

## 文件说明

```
xhs/
├── cli.py          命令行入口（typer）
├── scraper.py      Playwright 爬虫 + XHR 拦截核心逻辑
├── storage.py      SQLite 历史存储
├── display.py      Rich 终端渲染 + HTML 导出
└── requirements.txt
```

**本地数据存储位置：`~/.xhs/`**

| 文件 | 内容 |
|------|------|
| `cookies.json` | 登录态（Cookie） |
| `history.db` | 历史搜索结果（SQLite） |
