"""
display.py — Rich terminal rendering + HTML export.
"""

import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

console = Console()
err = Console(stderr=True)


def _fmt(n: int) -> str:
    """1873 → '1873',  23412 → '2.3w',  1100000 → '11.0w'."""
    if n >= 10_000:
        return f"{n / 10_000:.1f}w"
    return str(n) if n else "—"


# ── terminal views ────────────────────────────────────────────────────────────

def _fmt_fans(n: int) -> str:
    if n < 0:    return "—"
    if n >= 10_000: return f"{n/10_000:.1f}w"
    return str(n)


def show_results(notes: list[dict], keyword: str, days: int, viral_mode: bool = False) -> None:
    if not notes:
        console.print(
            f"\n[yellow]⚠️  未在最近 {days} 天内找到「{keyword}」的相关帖子。[/yellow]\n"
        )
        return

    sort_label = "按爆款系数排序" if viral_mode else "按点赞排序"
    viral_count = sum(1 for n in notes if n.get("is_viral")) if viral_mode else 0

    console.print()
    console.rule(
        Text.assemble(
            ("🔍 ", ""),
            (f"「{keyword}」", "bold white"),
            (f"  近{days}天 · {sort_label} · 共{len(notes)}条", "dim"),
            (f"  🔥{viral_count}个低粉爆款", "bold yellow") if viral_count else ("", ""),
        )
    )
    console.print()

    table = Table(box=box.SIMPLE_HEAD, show_lines=False, pad_edge=False, show_edge=False)
    table.add_column("#",      style="dim",        width=3,  justify="right")
    table.add_column("❤️ 赞",  style="bold red",   width=7,  justify="right")
    table.add_column("⭐收藏", style="yellow",     width=7,  justify="right")
    table.add_column("💬评论", style="cyan",       width=7,  justify="right")
    if viral_mode:
        table.add_column("👥粉丝",   style="magenta", width=8,  justify="right")
        table.add_column("🔥爆款系数", style="bold yellow", width=9, justify="right")
    table.add_column("日期",   style="dim",        width=11, justify="center")
    table.add_column("作者",   style="green",      width=14, no_wrap=True)
    table.add_column("标题",   style="white",      min_width=24)

    for i, n in enumerate(notes, 1):
        title_text = Text()
        if viral_mode and n.get("is_viral"):
            title_text.append("🔥 ", style="yellow")
        title_text.append(n["title"], style=f"link {n['url']}")

        row = [
            str(i),
            _fmt(n["likes"]),
            _fmt(n.get("collects", 0)),
            _fmt(n.get("comments", 0)),
        ]
        if viral_mode:
            row += [
                _fmt_fans(n.get("fans", -1)),
                str(n.get("viral_score", "—")),
            ]
        row += [n["published_at"], f"@{n['author']}", title_text]
        table.add_row(*row)

    console.print(table)
    if viral_mode:
        console.print("[dim]💡 爆款系数 = (赞+收藏+评论) ÷ 粉丝数，越高说明传播效率越强[/dim]")
    console.print("[dim]   支持超链接的终端中，标题可直接点击跳转原帖[/dim]\n")


def show_history(records: list[dict], keyword: str) -> None:
    if not records:
        console.print(f"\n[yellow]未找到「{keyword}」的历史搜索记录。[/yellow]\n")
        return

    console.print()
    console.rule(
        Text.assemble(("📈 ", ""), (f"「{keyword}」", "bold white"), ("  历史趋势", "dim"))
    )

    for rec in records:
        notes = rec["notes"]
        panel_title = (
            f"[dim]{rec['fetched_at']}[/dim]  "
            f"[cyan]近{rec['days']}天 · {len(notes)}条[/cyan]"
        )
        table = Table(box=box.MINIMAL, show_header=False, pad_edge=False, show_edge=False)
        table.add_column("#",    style="dim",      width=3,  justify="right")
        table.add_column("赞",   style="bold red", width=7,  justify="right")
        table.add_column("日期", style="dim",      width=11, justify="center")
        table.add_column("标题", style="white")

        for i, n in enumerate(notes[:5], 1):
            table.add_row(str(i), _fmt(n["likes"]), n["published_at"], n["title"])

        console.print(Panel(table, title=panel_title, border_style="dim", expand=False))

    console.print()


# ── HTML export ───────────────────────────────────────────────────────────────

_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>小红书搜索 — {keyword}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: #0f0f0f; color: #e8e8e8; font-family: -apple-system, "PingFang SC", sans-serif; padding: 24px; }}
  h1 {{ font-size: 1.2rem; font-weight: 600; margin-bottom: 4px; color: #ff2d55; }}
  .meta {{ font-size: .8rem; color: #666; margin-bottom: 24px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 16px; }}
  .card {{ background: #1a1a1a; border-radius: 12px; overflow: hidden; transition: transform .15s; }}
  .card:hover {{ transform: translateY(-3px); }}
  .card a {{ text-decoration: none; color: inherit; display: block; }}
  .thumb {{ width: 100%; aspect-ratio: 3/4; object-fit: cover; background: #2a2a2a; display: block; }}
  .thumb-placeholder {{ width: 100%; aspect-ratio: 3/4; background: #1f1f1f;
                        display: flex; align-items: center; justify-content: center;
                        font-size: 2rem; color: #333; }}
  .body {{ padding: 12px; }}
  .title {{ font-size: .9rem; font-weight: 600; line-height: 1.4; margin-bottom: 8px;
            display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .stats {{ display: flex; gap: 12px; font-size: .75rem; color: #888; margin-bottom: 6px; }}
  .stats span {{ display: flex; align-items: center; gap: 3px; }}
  .stat-likes {{ color: #ff2d55; font-weight: 600; }}
  .footer {{ display: flex; justify-content: space-between; font-size: .72rem; color: #555; }}
  .rank {{ position: absolute; top: 8px; left: 8px; background: rgba(0,0,0,.65);
           color: #fff; font-size: .7rem; font-weight: 700;
           padding: 2px 7px; border-radius: 99px; }}
  .viral-badge {{ position: absolute; top: 8px; right: 8px; background: #ff9500;
                  color: #000; font-size: .65rem; font-weight: 800;
                  padding: 2px 6px; border-radius: 99px; }}
  .wrap {{ position: relative; }}
  .viral-score {{ font-size: .72rem; color: #ff9500; font-weight: 700; margin-top: 2px; }}
</style>
</head>
<body>
<h1>🔍 搜索「{keyword}」</h1>
<p class="meta">近 {days} 天 · 按点赞排序 · {count} 条 · 导出于 {ts}</p>
<div class="grid">
{cards}
</div>
</body>
</html>
"""

_CARD_TEMPLATE = """\
  <div class="card">
    <a href="{url}" target="_blank">
      <div class="wrap">
{thumb}
        <span class="rank">#{rank}</span>
{viral_badge}
      </div>
      <div class="body">
        <div class="title">{title}</div>
        <div class="stats">
          <span class="stat-likes">❤️ {likes}</span>
          <span>⭐ {collects}</span>
          <span>💬 {comments}</span>
        </div>
{viral_score_row}
        <div class="footer">
          <span>@{author}</span>
          <span>{date}</span>
        </div>
      </div>
    </a>
  </div>"""


def export_html(
    notes: list[dict],
    keyword: str,
    days: int,
    out_path: Path | None = None,
    open_browser: bool = True,
    viral_mode: bool = False,
) -> Path:
    """Generate an HTML card grid and optionally open it in the browser."""
    if out_path is None:
        slug = keyword.replace(" ", "_")[:20]
        ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        suffix = "_viral" if viral_mode else ""
        out_path = Path.cwd() / f"xhs_{slug}{suffix}_{ts_str}.html"

    cards_html: list[str] = []
    for i, n in enumerate(notes, 1):
        cover = n.get("cover_url", "")
        if cover:
            thumb = f'        <img class="thumb" src="{html.escape(cover)}" loading="lazy" alt="">'
        else:
            thumb = '        <div class="thumb-placeholder">📷</div>'

        is_viral = viral_mode and n.get("is_viral", False)
        viral_badge = '        <span class="viral-badge">🔥 低粉爆款</span>' if is_viral else ""

        fans = n.get("fans", -1)
        score = n.get("viral_score", 0)
        if viral_mode and fans >= 0:
            viral_score_row = (
                f'        <div class="viral-score">'
                f'👥 {_fmt_fans(fans)} 粉丝 · 爆款系数 {score}</div>'
            )
        else:
            viral_score_row = ""

        cards_html.append(
            _CARD_TEMPLATE.format(
                rank=i,
                url=html.escape(n["url"]),
                thumb=thumb,
                viral_badge=viral_badge,
                title=html.escape(n["title"]),
                likes=_fmt(n["likes"]),
                collects=_fmt(n.get("collects", 0)),
                comments=_fmt(n.get("comments", 0)),
                viral_score_row=viral_score_row,
                author=html.escape(n["author"]),
                date=html.escape(n["published_at"]),
            )
        )

    page = _HTML_TEMPLATE.format(
        keyword=html.escape(keyword),
        days=days,
        count=len(notes),
        ts=datetime.now().strftime("%Y-%m-%d %H:%M"),
        cards="\n".join(cards_html),
    )

    out_path.write_text(page, encoding="utf-8")

    if open_browser:
        _open(out_path)

    return out_path


def generate_table_html(
    notes: list[dict],
    keyword: str,
    days: int,
    out_path: Path | None = None,
    open_browser: bool = True,
) -> Path:
    """
    Generate a light-theme interactive HTML table — sortable, searchable,
    cover thumbnails, fans count + viral score always shown.
    """
    if out_path is None:
        slug = keyword.replace(" ", "_")[:20]
        ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = Path.cwd() / f"xhs_{slug}_table_{ts_str}.html"

    # fans >= 0 means we actually fetched the data (viral mode was used)
    has_fans_data = any(n.get("fans", -1) >= 0 for n in notes)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    rows_json = json.dumps([
        {
            "rank":        i + 1,
            "cover":       n.get("cover_url", ""),
            "img_count":   len(n.get("image_urls", [])) or (1 if n.get("cover_url") else 0),
            "is_video":    n.get("type") == "video",
            "title":       n.get("title", ""),
            "url":         n.get("url", ""),
            "likes":       n.get("likes", 0),
            "collects":    n.get("collects", 0),
            "comments":    n.get("comments", 0),
            "total":       n.get("likes", 0) + n.get("collects", 0) + n.get("comments", 0),
            "fans":        n.get("fans", -1),
            "vscore":      n.get("viral_score", -1) if n.get("fans", -1) >= 0 else -1,
            "is_viral":    n.get("is_viral", False),
            "date":        n.get("published_at", "—"),
            "author":      n.get("author", "—"),
            "images":      n.get("image_urls", []),
        }
        for i, n in enumerate(notes)
    ], ensure_ascii=False)

    fans_tip = "已抓取（--viral 模式）" if has_fans_data else "运行 search --viral 后可获取"

    page_html = f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>小红书数据表 — {html.escape(keyword)}</title>
<style>
/* ── 护眼浅色主题 ── */
:root {{
  --bg:        #f4f2ed;
  --bg-card:   #ffffff;
  --bg-head:   #ece9e2;
  --bg-hover:  #edf2e8;
  --border:    #ddd9d0;
  --text:      #2c2a26;
  --muted:     #7a7670;
  --accent:    #5a7d4a;    /* 主绿色 */
  --likes:     #c0392b;
  --collects:  #b07800;
  --comments:  #2c6fad;
  --fans:      #6b4fa0;
  --vscore:    #a05000;
  --viral-bg:  #fff3cd;
  --viral-txt: #7a4500;
}}
* {{ box-sizing:border-box; margin:0; padding:0 }}
body {{
  background:var(--bg); color:var(--text);
  font-family:-apple-system,"PingFang SC","Helvetica Neue",sans-serif;
  font-size:13px; padding:24px 28px; line-height:1.5;
}}
h1 {{ font-size:1.15rem; color:var(--accent); margin-bottom:4px; font-weight:700 }}
.meta {{ color:var(--muted); font-size:.78rem; margin-bottom:18px }}
.toolbar {{
  display:flex; gap:10px; align-items:center;
  margin-bottom:16px; flex-wrap:wrap;
}}
.search {{
  background:var(--bg-card); border:1.5px solid var(--border);
  color:var(--text); border-radius:8px; padding:6px 14px;
  font-size:13px; width:280px; outline:none; transition:border-color .15s;
}}
.search:focus {{ border-color:var(--accent) }}
.badge {{
  background:var(--bg-card); border:1px solid var(--border);
  color:var(--muted); border-radius:6px; padding:5px 11px; font-size:.75rem;
}}
.hint {{
  font-size:.73rem; color:var(--muted);
  background:var(--bg-card); border:1px dashed var(--border);
  border-radius:6px; padding:4px 10px;
}}
/* ── table ── */
.table-wrap {{ overflow-x:auto; border-radius:10px; border:1px solid var(--border); background:var(--bg-card) }}
table {{ width:100%; border-collapse:collapse; table-layout:auto }}
thead th {{
  background:var(--bg-head); color:var(--muted);
  font-weight:600; font-size:.72rem;
  padding:10px 12px; text-align:left;
  border-bottom:1.5px solid var(--border);
  cursor:pointer; user-select:none; white-space:nowrap;
  position:sticky; top:0; z-index:2;
}}
thead th:hover {{ color:var(--text); background:#e4e0d8 }}
thead th.sort-asc::after  {{ content:" ▲"; color:var(--accent); font-size:.65rem }}
thead th.sort-desc::after {{ content:" ▼"; color:var(--accent); font-size:.65rem }}
thead th.no-sort {{ cursor:default }}
tbody tr {{ border-bottom:1px solid #edeae3; transition:background .1s }}
tbody tr:last-child {{ border-bottom:none }}
tbody tr:hover {{ background:var(--bg-hover) }}
tbody tr.viral-row {{ background:#fffbf0 }}
tbody tr.viral-row:hover {{ background:#fff3d6 }}
td {{ padding:9px 12px; vertical-align:middle }}
/* ── column widths ── */
.c-rank   {{ width:36px;  text-align:right; color:var(--muted); font-size:.8rem }}
.c-cover  {{ width:60px  }}
.c-type   {{ width:32px;  text-align:center; font-size:.9rem }}
.c-title  {{ min-width:180px }}
.c-num    {{ width:72px;  text-align:right; white-space:nowrap; font-variant-numeric:tabular-nums }}
.c-fans   {{ width:78px;  text-align:right; white-space:nowrap }}
.c-vscore {{ width:80px;  text-align:right; white-space:nowrap }}
.c-date   {{ width:92px;  white-space:nowrap; color:var(--muted) }}
.c-author {{ width:120px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis }}
/* ── thumbnail ── */
.thumb-wrap {{
  position:relative; display:inline-block;
  cursor:pointer; border-radius:6px; overflow:hidden;
  box-shadow:0 1px 4px rgba(0,0,0,.10);
}}
.thumb {{
  width:46px; height:46px; object-fit:cover;
  display:block; background:#e8e5de;
}}
.img-badge {{
  position:absolute; bottom:2px; right:2px;
  background:rgba(0,0,0,.55); color:#fff;
  font-size:.5rem; padding:1px 4px; border-radius:3px; line-height:1.5;
}}
.no-cover {{
  width:46px; height:46px; border-radius:6px; background:#ece9e2;
  display:flex; align-items:center; justify-content:center;
  color:#bbb; font-size:1.1rem;
}}
/* ── title ── */
.title-link {{
  color:var(--text); text-decoration:none; font-weight:500; line-height:1.45;
  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden;
}}
.title-link:hover {{ color:var(--accent); text-decoration:underline }}
.viral-tag {{
  display:inline-block; background:var(--viral-bg); color:var(--viral-txt);
  font-size:.6rem; font-weight:700; padding:1px 5px;
  border-radius:3px; margin-right:5px; vertical-align:middle;
  border:1px solid #f0d080;
}}
/* ── stat colors ── */
.likes   {{ color:var(--likes);    font-weight:600 }}
.collects{{ color:var(--collects); font-weight:600 }}
.comments{{ color:var(--comments); font-weight:600 }}
.total   {{ color:var(--muted) }}
.fans    {{ color:var(--fans) }}
.vscore  {{ color:var(--vscore);   font-weight:600 }}
.dim     {{ color:var(--muted) }}
.no-data {{ color:#c8c4bc; font-size:.8rem }}
/* ── image preview ── */
.overlay {{
  display:none; position:fixed; inset:0;
  background:rgba(30,25,20,.82); z-index:200;
  align-items:center; justify-content:center;
}}
.overlay.show {{ display:flex }}
.overlay img  {{ max-height:88vh; max-width:88vw; border-radius:10px; box-shadow:0 8px 40px rgba(0,0,0,.4) }}
.ov-close {{ position:fixed; top:18px; right:22px; font-size:1.9rem; color:#fff; background:none; border:none; cursor:pointer; line-height:1 }}
.ov-nav   {{ position:fixed; top:50%; transform:translateY(-50%); background:rgba(255,255,255,.18); border:none; color:#fff; font-size:1.6rem; padding:10px 16px; cursor:pointer; border-radius:8px }}
.ov-prev  {{ left:14px }} .ov-next {{ right:14px }}
/* ── no results ── */
.empty {{ text-align:center; color:var(--muted); padding:56px; font-size:.95rem }}
</style>
</head>
<body>

<h1>📊 小红书数据表 · 「{html.escape(keyword)}」</h1>
<p class="meta">近 {days} 天 &nbsp;·&nbsp; 共 {len(notes)} 条 &nbsp;·&nbsp; 导出于 {ts}</p>

<div class="toolbar">
  <input class="search" id="q" placeholder="🔍 搜索标题或作者名…" oninput="filter()">
  <span class="badge" id="cnt">{len(notes)} 条</span>
  <span class="badge">点列标题排序</span>
  <span class="badge">点封面看大图 · ← → 切换</span>
  <span class="hint">👥粉丝数据：{fans_tip}</span>
</div>

<div class="table-wrap">
<table id="tbl">
<thead><tr>
  <th class="c-rank no-sort">#</th>
  <th class="c-cover no-sort">封面</th>
  <th class="c-type no-sort">类型</th>
  <th class="c-title" data-col="title">标题</th>
  <th class="c-num"   data-col="likes">❤️ 赞</th>
  <th class="c-num"   data-col="collects">⭐ 收藏</th>
  <th class="c-num"   data-col="comments">💬 评论</th>
  <th class="c-num"   data-col="total">总互动</th>
  <th class="c-fans"  data-col="fans">👥 粉丝</th>
  <th class="c-vscore" data-col="vscore">🔥 爆款系数</th>
  <th class="c-date"  data-col="date">日期</th>
  <th class="c-author" data-col="author">作者</th>
</tr></thead>
<tbody id="tbody"></tbody>
</table>
</div>
<p class="empty" id="empty" style="display:none">没有匹配的结果</p>

<div class="overlay" id="ov" onclick="ovClose(event)">
  <button class="ov-close" onclick="hideOv()">&times;</button>
  <button class="ov-nav ov-prev" onclick="ovNav(-1,event)">&#8249;</button>
  <img id="ov-img" src="" alt="">
  <button class="ov-nav ov-next" onclick="ovNav(1,event)">&#8250;</button>
</div>

<script>
const DATA={rows_json};
let sCol='rank', sDir=1, imgs=[], imgIdx=0;

const fmt = n => n < 0 ? '<span class="no-data">—</span>'
  : n >= 10000 ? (n/10000).toFixed(1)+'w'
  : n.toLocaleString();

const fmtV = v => v < 0 ? '<span class="no-data" title="运行 search --viral 获取">—</span>'
  : `<span class="vscore">${{v.toFixed(2)}}</span>`;

function render(rows) {{
  const tb = document.getElementById('tbody');
  document.getElementById('empty').style.display = rows.length ? 'none' : '';
  document.getElementById('cnt').textContent = rows.length + ' 条';
  if (!rows.length) {{ tb.innerHTML=''; return; }}

  tb.innerHTML = rows.map(r => {{
    const allImgs = r.images && r.images.length ? r.images : (r.cover ? [r.cover] : []);
    const imgJson = JSON.stringify(allImgs).replace(/"/g,'&quot;');
    const thumb = r.cover
      ? `<div class="thumb-wrap" onclick="ovOpen('${{imgJson}}',0)">
           <img class="thumb" src="${{r.cover}}" loading="lazy" onerror="this.parentElement.innerHTML='<div class=no-cover>📷</div>'">
           ${{r.img_count>1?`<span class="img-badge">${{r.img_count}}张</span>`:''}}
         </div>`
      : `<div class="no-cover">📷</div>`;

    const viralTag = r.is_viral ? '<span class="viral-tag">🔥低粉爆款</span>' : '';
    const typeIcon = r.is_video ? '🎬' : '🖼';

    return `<tr${{r.is_viral?' class="viral-row"':''}}>
      <td class="c-rank dim">${{r.rank}}</td>
      <td class="c-cover">${{thumb}}</td>
      <td class="c-type" title="${{r.is_video?'视频':'图文'}}">${{typeIcon}}</td>
      <td class="c-title">${{viralTag}}<a class="title-link" href="${{r.url}}" target="_blank">${{r.title}}</a></td>
      <td class="c-num likes">${{fmt(r.likes)}}</td>
      <td class="c-num collects">${{fmt(r.collects)}}</td>
      <td class="c-num comments">${{fmt(r.comments)}}</td>
      <td class="c-num total">${{fmt(r.total)}}</td>
      <td class="c-fans fans">${{fmt(r.fans)}}</td>
      <td class="c-vscore">${{fmtV(r.vscore)}}</td>
      <td class="c-date">${{r.date}}</td>
      <td class="c-author"><span title="@${{r.author}}" style="color:var(--accent)">@${{r.author}}</span></td>
    </tr>`;
  }}).join('');
}}

function sort(rows) {{
  return [...rows].sort((a,b) => {{
    let va=a[sCol], vb=b[sCol];
    return (typeof va==='string' ? va.localeCompare(vb) : va-vb) * sDir;
  }});
}}

function filter() {{
  const q = document.getElementById('q').value.toLowerCase();
  render(sort(q ? DATA.filter(r=>r.title.toLowerCase().includes(q)||r.author.toLowerCase().includes(q)) : DATA));
}}

document.querySelectorAll('thead th[data-col]').forEach(th => {{
  th.addEventListener('click', () => {{
    const c = th.dataset.col;
    sDir = sCol===c ? -sDir : -1; sCol = c;
    document.querySelectorAll('thead th').forEach(t=>t.classList.remove('sort-asc','sort-desc'));
    th.classList.add(sDir===1?'sort-asc':'sort-desc');
    filter();
  }});
}});

function ovOpen(jsonStr, idx) {{
  const arr = typeof jsonStr==='string' ? JSON.parse(jsonStr.replace(/&quot;/g,'"')) : jsonStr;
  if (!arr.length) return;
  imgs=arr; imgIdx=idx;
  document.getElementById('ov-img').src=arr[idx];
  document.getElementById('ov').classList.add('show');
}}
function hideOv() {{ document.getElementById('ov').classList.remove('show'); }}
function ovClose(e) {{ if(e.target===document.getElementById('ov')) hideOv(); }}
function ovNav(d,e) {{
  e.stopPropagation();
  imgIdx=(imgIdx+d+imgs.length)%imgs.length;
  document.getElementById('ov-img').src=imgs[imgIdx];
}}
document.addEventListener('keydown', e=>{{
  if(e.key==='Escape') hideOv();
  if(e.key==='ArrowLeft')  ovNav(-1,{{stopPropagation:():{{}}}});
  if(e.key==='ArrowRight') ovNav(1,{{stopPropagation:():{{}}}});
}});

render(sort(DATA));
</script>
</body>
</html>"""

    out_path.write_text(page_html, encoding="utf-8")
    if open_browser:
        _open(out_path)
    return out_path


def _open(path: Path) -> None:
    """Open a file in the default browser, cross-platform."""
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        elif sys.platform.startswith("linux"):
            subprocess.run(["xdg-open", str(path)], check=False)
        else:
            import os
            os.startfile(str(path))  # type: ignore[attr-defined]  # Windows
    except Exception:
        pass
