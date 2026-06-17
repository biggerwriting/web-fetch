"""
display.py — Rich terminal rendering + HTML export.
"""

import html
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
