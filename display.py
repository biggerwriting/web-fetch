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
    Generate a rich interactive HTML table — sortable, searchable, with
    cover thumbnails, all stats, and viral data if present.
    Opens automatically in the default browser.
    """
    if out_path is None:
        slug = keyword.replace(" ", "_")[:20]
        ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = Path.cwd() / f"xhs_{slug}_table_{ts_str}.html"

    has_viral = any("viral_score" in n for n in notes)

    # Build JSON data blob for the table JS
    rows_json = json.dumps([
        {
            "rank":         i + 1,
            "cover":        n.get("cover_url", ""),
            "img_count":    len(n.get("image_urls", [])) or (1 if n.get("cover_url") else 0),
            "type":         "🎬" if n.get("type") == "video" else "🖼",
            "title":        n.get("title", ""),
            "url":          n.get("url", ""),
            "likes":        n.get("likes", 0),
            "collects":     n.get("collects", 0),
            "comments":     n.get("comments", 0),
            "total":        n.get("likes", 0) + n.get("collects", 0) + n.get("comments", 0),
            "date":         n.get("published_at", "—"),
            "author":       n.get("author", "—"),
            "author_uid":   n.get("author_user_id", ""),
            "fans":         n.get("fans", -1),
            "viral_score":  n.get("viral_score", 0),
            "is_viral":     n.get("is_viral", False),
            "images":       n.get("image_urls", []),
        }
        for i, n in enumerate(notes)
    ], ensure_ascii=False)

    viral_col_header = "<th data-col='fans'>👥粉丝</th><th data-col='viral_score'>🔥爆款系数</th>" if has_viral else ""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    page_html = f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>小红书数据表 — {html.escape(keyword)}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#0d0d0d;color:#e0e0e0;font-family:-apple-system,"PingFang SC",sans-serif;font-size:13px;padding:20px}}
h1{{font-size:1.1rem;color:#ff2d55;margin-bottom:4px}}
.meta{{color:#555;font-size:.78rem;margin-bottom:16px}}
.toolbar{{display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap}}
.search{{background:#1a1a1a;border:1px solid #333;color:#e0e0e0;border-radius:6px;padding:6px 12px;font-size:13px;width:260px;outline:none}}
.search:focus{{border-color:#ff2d55}}
.badge{{background:#1a1a1a;border:1px solid #333;color:#888;border-radius:6px;padding:5px 10px;font-size:.75rem}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}}
thead th{{background:#141414;color:#888;font-weight:600;font-size:.75rem;text-transform:uppercase;
          letter-spacing:.04em;padding:8px 10px;text-align:left;border-bottom:1px solid #222;
          cursor:pointer;user-select:none;white-space:nowrap;position:sticky;top:0;z-index:2}}
thead th:hover{{color:#e0e0e0;background:#1c1c1c}}
thead th.sort-asc::after{{content:" ▲";color:#ff2d55}}
thead th.sort-desc::after{{content:" ▼";color:#ff2d55}}
tbody tr{{border-bottom:1px solid #181818;transition:background .12s}}
tbody tr:hover{{background:#161616}}
td{{padding:8px 10px;vertical-align:middle}}
.col-rank{{width:38px;color:#444;text-align:right}}
.col-cover{{width:64px}}
.col-type{{width:36px;text-align:center}}
.col-title{{width:auto;min-width:160px}}
.col-num{{width:64px;text-align:right;font-variant-numeric:tabular-nums}}
.col-date{{width:90px;color:#666}}
.col-author{{width:110px;color:#52c41a;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.col-fans{{width:72px;text-align:right;color:#b37feb}}
.col-viral{{width:80px;text-align:right;color:#ff9500}}
.thumb-wrap{{position:relative;display:inline-block}}
.thumb{{width:48px;height:48px;object-fit:cover;border-radius:5px;display:block;background:#1e1e1e}}
.img-count{{position:absolute;bottom:2px;right:2px;background:rgba(0,0,0,.75);color:#fff;
            font-size:.55rem;padding:1px 4px;border-radius:3px;line-height:1.4}}
.thumb-placeholder{{width:48px;height:48px;border-radius:5px;background:#1e1e1e;
                    display:flex;align-items:center;justify-content:center;font-size:1.2rem;color:#333}}
.title-link{{color:#e0e0e0;text-decoration:none;line-height:1.4;
             display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}}
.title-link:hover{{color:#ff2d55}}
.viral-badge{{display:inline-block;background:#ff9500;color:#000;font-size:.6rem;font-weight:800;
              padding:1px 5px;border-radius:3px;margin-right:4px;vertical-align:middle}}
.likes{{color:#ff2d55}}.collects{{color:#ffc107}}.comments{{color:#40a9ff}}
.fans{{color:#b37feb}}.vscore{{color:#ff9500;font-weight:600}}
.total{{color:#888;font-size:.75rem}}
.preview-overlay{{display:none;position:fixed;inset:0;background:rgba(0,0,0,.88);
                  z-index:100;align-items:center;justify-content:center;gap:12px}}
.preview-overlay.show{{display:flex}}
.preview-overlay img{{max-height:85vh;max-width:85vw;border-radius:8px;object-fit:contain}}
.preview-close{{position:fixed;top:20px;right:24px;color:#fff;font-size:1.8rem;cursor:pointer;
                background:none;border:none;line-height:1}}
.preview-nav{{position:fixed;top:50%;transform:translateY(-50%);background:rgba(255,255,255,.12);
              border:none;color:#fff;font-size:1.5rem;padding:12px 16px;cursor:pointer;border-radius:6px}}
.preview-prev{{left:12px}}.preview-next{{right:12px}}
.no-results{{text-align:center;color:#444;padding:48px;font-size:1rem}}
</style>
</head>
<body>
<h1>📊 小红书数据表 — 「{html.escape(keyword)}」</h1>
<p class="meta">近 {days} 天 · 共 {len(notes)} 条 · 导出于 {ts}</p>
<div class="toolbar">
  <input class="search" id="search" placeholder="🔍 搜索标题或作者…" oninput="filterRows()">
  <span class="badge" id="count-badge">{len(notes)} 条</span>
  <span class="badge">点击列标题排序</span>
  <span class="badge">点击封面查看大图</span>
</div>
<table id="tbl">
  <thead><tr>
    <th class="col-rank" data-col="rank">#</th>
    <th class="col-cover" style="cursor:default">封面</th>
    <th class="col-type" data-col="type">类型</th>
    <th class="col-title" data-col="title">标题</th>
    <th class="col-num" data-col="likes">❤️赞</th>
    <th class="col-num" data-col="collects">⭐收藏</th>
    <th class="col-num" data-col="comments">💬评论</th>
    <th class="col-num" data-col="total">总互动</th>
    {viral_col_header}
    <th class="col-date" data-col="date">日期</th>
    <th class="col-author" data-col="author">作者</th>
  </tr></thead>
  <tbody id="tbody"></tbody>
</table>
<p class="no-results" id="no-results" style="display:none">没有匹配的结果</p>

<!-- Image preview overlay -->
<div class="preview-overlay" id="overlay" onclick="closePreview(event)">
  <button class="preview-close" onclick="hideOverlay()">&times;</button>
  <button class="preview-nav preview-prev" onclick="navPreview(-1,event)">&#8249;</button>
  <img id="preview-img" src="" alt="">
  <button class="preview-nav preview-next" onclick="navPreview(1,event)">&#8250;</button>
</div>

<script>
const DATA = {rows_json};
let sortCol = 'rank', sortDir = 1;
let currentImages = [], currentIdx = 0;

function fmt(n) {{
  if (n < 0) return '—';
  if (n >= 10000) return (n/10000).toFixed(1)+'w';
  return n.toLocaleString();
}}

function renderRows(rows) {{
  const tbody = document.getElementById('tbody');
  if (!rows.length) {{
    tbody.innerHTML = '';
    document.getElementById('no-results').style.display = '';
    document.getElementById('count-badge').textContent = '0 条';
    return;
  }}
  document.getElementById('no-results').style.display = 'none';
  document.getElementById('count-badge').textContent = rows.length + ' 条';

  tbody.innerHTML = rows.map(r => {{
    const cover = r.cover
      ? `<div class="thumb-wrap" onclick="openPreview(${{JSON.stringify(r.images || [r.cover]).replace(/"/g,'&quot;')}}, 0)">
           <img class="thumb" src="${{r.cover}}" loading="lazy" onerror="this.style.display='none'">
           ${{r.img_count > 1 ? `<span class="img-count">${{r.img_count}}张</span>` : ''}}
         </div>`
      : `<div class="thumb-placeholder">📷</div>`;

    const viralBadge = r.is_viral ? '<span class="viral-badge">🔥低粉爆款</span>' : '';
    const viralCols = DATA.length && 'viral_score' in DATA[0]
      ? `<td class="col-fans fans">${{fmt(r.fans)}}</td>
         <td class="col-viral vscore">${{r.viral_score || '—'}}</td>`
      : '';

    return `<tr>
      <td class="col-rank">${{r.rank}}</td>
      <td class="col-cover">${{cover}}</td>
      <td class="col-type" title="${{r.type==='🎬'?'视频':'图文'}}">${{r.type}}</td>
      <td class="col-title">
        ${{viralBadge}}
        <a class="title-link" href="${{r.url}}" target="_blank">${{r.title}}</a>
      </td>
      <td class="col-num likes">${{fmt(r.likes)}}</td>
      <td class="col-num collects">${{fmt(r.collects)}}</td>
      <td class="col-num comments">${{fmt(r.comments)}}</td>
      <td class="col-num total">${{fmt(r.total)}}</td>
      ${{viralCols}}
      <td class="col-date">${{r.date}}</td>
      <td class="col-author" title="@${{r.author}}">@${{r.author}}</td>
    </tr>`;
  }}).join('');
}}

function filterRows() {{
  const q = document.getElementById('search').value.toLowerCase();
  const rows = q
    ? DATA.filter(r => r.title.toLowerCase().includes(q) || r.author.toLowerCase().includes(q))
    : DATA;
  renderRows(sortRows(rows));
}}

function sortRows(rows) {{
  return [...rows].sort((a, b) => {{
    let va = a[sortCol], vb = b[sortCol];
    if (typeof va === 'string') return va.localeCompare(vb) * sortDir;
    return (va - vb) * sortDir;
  }});
}}

document.querySelectorAll('thead th[data-col]').forEach(th => {{
  th.addEventListener('click', () => {{
    const col = th.dataset.col;
    if (sortCol === col) {{ sortDir *= -1; }}
    else {{ sortCol = col; sortDir = -1; }}
    document.querySelectorAll('thead th').forEach(t => t.classList.remove('sort-asc','sort-desc'));
    th.classList.add(sortDir === 1 ? 'sort-asc' : 'sort-desc');
    filterRows();
  }});
}});

function openPreview(imagesJson, idx) {{
  const images = typeof imagesJson === 'string' ? JSON.parse(imagesJson) : imagesJson;
  if (!images.length) return;
  currentImages = images;
  currentIdx = idx;
  document.getElementById('preview-img').src = images[idx];
  document.getElementById('overlay').classList.add('show');
}}
function hideOverlay() {{ document.getElementById('overlay').classList.remove('show'); }}
function closePreview(e) {{ if (e.target === document.getElementById('overlay')) hideOverlay(); }}
function navPreview(dir, e) {{
  e.stopPropagation();
  currentIdx = (currentIdx + dir + currentImages.length) % currentImages.length;
  document.getElementById('preview-img').src = currentImages[currentIdx];
}}
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') hideOverlay();
  if (e.key === 'ArrowLeft') navPreview(-1, {{stopPropagation:()=>{{}}}});
  if (e.key === 'ArrowRight') navPreview(1, {{stopPropagation:()=>{{}}}});
}});

// Initial render
renderRows(sortRows(DATA));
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
