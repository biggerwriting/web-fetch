"""
cli.py — Entry point for the xhs command-line tool.

Usage:
  python cli.py login                          # one-time browser login
  python cli.py search "写作"                  # top 10 posts, last 7 days
  python cli.py search "写作" --days 14 -n 20  # customise window & count
  python cli.py export "写作"                  # re-export last search as HTML
  python cli.py history "写作"                 # trend view of past searches
"""

import asyncio
import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

import display
import scraper
import storage

app = typer.Typer(
    name="xhs",
    help="小红书热点搜索 — 查找近 N 天点赞最多的帖子",
    add_completion=False,
    pretty_exceptions_show_locals=False,
)

console = Console()
err_console = Console(stderr=True)


# ── commands ──────────────────────────────────────────────────────────────────

@app.command(name="help")
def help_cmd() -> None:
    """显示所有命令的快速参考。"""
    from rich.table import Table
    from rich import box as rbox
    from rich.panel import Panel

    console.print()
    console.print(Panel(
        "[bold green]xhs[/bold green] — 小红书热点搜索 CLI",
        subtitle="python cli.py <命令> --help 查看单条命令详情",
        border_style="green", expand=False,
    ))
    console.print()

    t = Table(box=rbox.SIMPLE_HEAD, pad_edge=False, show_edge=False, show_lines=False)
    t.add_column("命令",   style="bold cyan",  min_width=12)
    t.add_column("说明",   style="white",      min_width=36)
    t.add_column("常用参数", style="dim",       min_width=28)

    rows = [
        ("login",   "首次登录，打开浏览器扫码",              "（无参数）"),
        ("search",  "搜索关键词，找热门帖子",                 "--days 30  --top 20  --html  --viral"),
        ("view",    "生成可排序/搜索的 HTML 数据表",          "--out 路径  --no-open"),
        ("export",  "导出卡片式 HTML（带封面图）",             "--out 路径  --no-open"),
        ("browse",  "开浏览器搜索，监控访问页面自动入库",        "--days 7"),
        ("history", "对比某关键词的历史搜索趋势",              "--limit 10"),
        ("keywords","列出所有搜过的关键词和次数",              "（无参数）"),
        ("help",    "显示本帮助",                            "（无参数）"),
    ]
    for cmd, desc, params in rows:
        t.add_row(cmd, desc, params)
    console.print(t)

    console.print()
    console.print("[bold]常用流程[/bold]")
    console.print("  [dim]# 首次使用[/dim]")
    console.print("  python cli.py login")
    console.print()
    console.print("  [dim]# 日常使用[/dim]")
    console.print("  python cli.py search \"写作\" --days 30          [dim]# 搜索[/dim]")
    console.print("  python cli.py view   \"写作\"                     [dim]# 表格查看[/dim]")
    console.print("  python cli.py search \"写作\" --days 30 --viral   [dim]# 补抓粉丝数[/dim]")
    console.print("  python cli.py browse \"写作\"                     [dim]# 边浏览边自动入库[/dim]")
    console.print()
    console.print("[dim]数据存储：~/.xhs/profile/（登录态）  ~/.xhs/history.db（历史）[/dim]")
    console.print()


@app.command()
def login() -> None:
    """首次使用：打开浏览器手动完成登录，保存 Cookie 供后续复用。"""
    asyncio.run(scraper.login())


@app.command()
def search(
    keyword: str = typer.Argument(..., help="搜索关键词，例如：写作"),
    days: int = typer.Option(
        7, "--days", "-d",
        help="只看最近 N 天内发布的帖子",
        min=1, max=90,
    ),
    top: int = typer.Option(
        10, "--top", "-n",
        help="返回点赞最多的前 N 条",
        min=1, max=50,
    ),
    save: bool = typer.Option(
        True, "--save/--no-save",
        help="是否将本次结果保存到本地历史",
    ),
    html: bool = typer.Option(
        False, "--html",
        help="搜索完成后自动导出 HTML 并在浏览器中打开",
    ),
    viral: bool = typer.Option(
        False, "--viral",
        help="低粉爆款模式：额外抓取作者粉丝数，按爆款系数排序（较慢）",
    ),
    fans_max: int = typer.Option(
        50000, "--fans-max",
        help="低粉爆款模式：粉丝数低于此值才标记为爆款（默认 5 万）",
    ),
    deep: bool = typer.Option(
        False, "--deep",
        help="深度模式：真实点击抓取帖子正文、评论和作者主页（较慢）",
    ),
    force_refetch: bool = typer.Option(
        False, "--force-refetch",
        help="深度模式：强制重新抓取已有数据",
    ),
) -> None:
    """搜索近 N 天内点赞最多的小红书帖子。加 --viral 可找低粉爆款；加 --deep 抓取完整正文。"""
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
    ) as progress:
        task = progress.add_task(
            f"正在搜索「{keyword}」（近{days}天，取前{top}条）…",
            total=None,
        )
        try:
            notes = asyncio.run(scraper.search(keyword, days=days, top=top))
        except FileNotFoundError as exc:
            err_console.print(f"\n[bold red]错误：[/bold red]{exc}\n")
            raise typer.Exit(code=1)
        except Exception as exc:
            err_console.print(
                f"\n[bold red]搜索失败：[/bold red]{exc}\n"
                "[dim]提示：Cookie 可能已过期，请重新运行 `python cli.py login`[/dim]\n"
            )
            raise typer.Exit(code=1)

        if viral and notes:
            progress.update(task, description=f"正在抓取 {len({n['author_user_id'] for n in notes if n.get('author_user_id')})} 位作者的粉丝数…")
            asyncio.run(scraper.enrich_with_viral_data(notes, max_fans_threshold=fans_max))
            # Re-sort by viral_score when in viral mode
            notes.sort(key=lambda n: n.get("viral_score", 0), reverse=True)

    display.show_results(notes, keyword, days, viral_mode=viral)

    if save and notes:
        storage.save(keyword, days, top, notes)
        console.print("[dim]💾 结果已保存到本地历史[/dim]\n")

    if html and notes:
        path = display.export_html(notes, keyword, days, viral_mode=viral)
        console.print(f"[green]✅ HTML 已导出：[/green][dim]{path}[/dim]\n")

    if deep and notes:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            transient=True,
        ) as progress:
            progress.add_task(
                f"深度抓取 {len(notes)} 篇帖子（正文+评论+作者）…", total=None
            )
            asyncio.run(
                scraper.deep_fetch_notes(notes, keyword=keyword, force_refetch=force_refetch)
            )


@app.command()
def export(
    keyword: str = typer.Argument(..., help="关键词（导出该词最近一次搜索结果）"),
    out: Optional[Path] = typer.Option(
        None, "--out", "-o",
        help="输出文件路径（默认：当前目录 xhs_<keyword>_<时间>.html）",
    ),
    no_open: bool = typer.Option(
        False, "--no-open",
        help="不自动打开浏览器",
    ),
) -> None:
    """将最近一次搜索结果导出为 HTML，在浏览器中带图查看。"""
    records = storage.load(keyword, limit=1)
    if not records:
        err_console.print(
            f"\n[yellow]未找到「{keyword}」的历史记录，请先运行 search 命令。[/yellow]\n"
        )
        raise typer.Exit(code=1)

    notes = records[0]["notes"]
    days  = records[0]["days"]
    viral_mode = any(n.get("viral_score") is not None for n in notes)
    path = display.export_html(
        notes, keyword, days,
        out_path=out,
        open_browser=not no_open,
        viral_mode=viral_mode,
    )
    console.print(f"[green]✅ 已导出 {len(notes)} 条结果：[/green][dim]{path}[/dim]\n")


@app.command()
def view(
    keyword: str = typer.Argument(..., help="查看该关键词最近一次搜索结果"),
    out: Optional[Path] = typer.Option(
        None, "--out", "-o",
        help="输出文件路径（默认：当前目录）",
    ),
    no_open: bool = typer.Option(False, "--no-open", help="只生成文件，不打开浏览器"),
) -> None:
    """生成可排序/可搜索的 HTML 数据表（带封面缩略图、点击查看大图）。"""
    records = storage.load(keyword, limit=1)
    if not records:
        err_console.print(f"\n[yellow]未找到「{keyword}」的历史记录，请先运行 search 命令。[/yellow]\n")
        raise typer.Exit(code=1)

    notes = records[0]["notes"]
    days  = records[0]["days"]
    path = display.generate_table_html(
        notes, keyword, days,
        out_path=out,
        open_browser=not no_open,
    )
    console.print(f"[green]✅ 数据表已生成（{len(notes)} 条）：[/green][dim]{path}[/dim]\n")


@app.command()
def keywords() -> None:
    """列出所有搜索过的关键词及搜索次数。"""
    rows = storage.list_keywords()
    if not rows:
        console.print("\n[yellow]还没有任何搜索记录。[/yellow]\n")
        return

    from rich.table import Table
    from rich import box
    console.print()
    table = Table(box=box.SIMPLE_HEAD, pad_edge=False, show_edge=False)
    table.add_column("关键词", style="bold white", min_width=12)
    table.add_column("搜索次数", style="cyan",  width=10, justify="right")
    table.add_column("最近搜索时间", style="dim", width=20)
    for r in rows:
        table.add_row(r["keyword"], str(r["count"]), r["last_at"])
    console.print(table)
    console.print(f"[dim]共 {len(rows)} 个关键词[/dim]\n")


@app.command()
def history(
    keyword: str = typer.Argument(..., help="查看该关键词的历史搜索记录"),
    limit: int = typer.Option(
        5, "--limit", "-n",
        help="显示最近 N 次记录",
        min=1, max=20,
    ),
) -> None:
    """查看某关键词的历史搜索记录（可用于热度趋势对比）。"""
    records = storage.load(keyword, limit=limit)
    display.show_history(records, keyword)


@app.command()
def browse(
    keyword: str = typer.Argument(..., help="搜索关键词"),
    days: int = typer.Option(
        7, "--days", "-d",
        help="搜索近 N 天内的热帖",
        min=1, max=90,
    ),
) -> None:
    """
    打开浏览器搜索，浏览器保持打开；
    你访问的帖子页 / 用户主页自动保存到本地数据库。
    按 Ctrl+C 停止监控。
    """
    try:
        asyncio.run(scraper.browse_and_monitor(keyword, days=days))
    except FileNotFoundError as exc:
        err_console.print(f"\n[bold red]错误：[/bold red]{exc}\n")
        raise typer.Exit(code=1)
    except KeyboardInterrupt:
        console.print("\n[dim]已停止[/dim]\n")


serve_app = typer.Typer(help="本地 Web 服务管理")
app.add_typer(serve_app, name="serve")

_PID_FILE = Path.home() / ".xhs" / "server.pid"


@serve_app.command(name="start")
def serve_start(
    port: int = typer.Option(8765, "--port", "-p", help="监听端口"),
    no_open: bool = typer.Option(False, "--no-open", help="不自动打开浏览器"),
) -> None:
    """后台启动本地 Web 服务（http://localhost:<port>）。"""
    if _PID_FILE.exists():
        parts = _PID_FILE.read_text().strip().split()
        running_port = int(parts[0]) if len(parts) == 2 else port
        running_pid  = int(parts[-1])
        try:
            os.kill(running_pid, 0)
            # Verify it's actually our web server (not a PID-reused unrelated process)
            try:
                with socket.create_connection(("127.0.0.1", running_port), timeout=1):
                    pass
                console.print(
                    f"[yellow]服务已在运行中（PID {running_pid}），"
                    f"访问 http://localhost:{running_port}[/yellow]\n"
                )
                return
            except OSError:
                _PID_FILE.unlink(missing_ok=True)
        except OSError:
            _PID_FILE.unlink(missing_ok=True)

    web_dir = Path(__file__).parent
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "web.server:app",
            "--host", "127.0.0.1",
            "--port", str(port),
            "--log-level", "warning",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(web_dir),
    )
    _PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    _PID_FILE.write_text(f"{port} {proc.pid}")

    console.print(f"[green]✅ Web 服务启动中…[/green]")
    time.sleep(1.5)

    if not no_open:
        webbrowser.open(f"http://localhost:{port}")

    console.print(
        f"[green]🌐 http://localhost:{port}[/green]\n"
        f"[dim]   PID: {proc.pid}  |  停止: python cli.py serve stop[/dim]\n"
    )


@serve_app.command(name="stop")
def serve_stop() -> None:
    """停止后台 Web 服务。"""
    if not _PID_FILE.exists():
        console.print("[yellow]没有运行中的 Web 服务。[/yellow]\n")
        return
    parts = _PID_FILE.read_text().strip().split()
    pid = int(parts[-1])  # last element is always pid
    try:
        os.kill(pid, signal.SIGTERM)
        _PID_FILE.unlink(missing_ok=True)
        console.print(f"[green]✅ Web 服务已停止（PID {pid}）。[/green]\n")
    except OSError:
        _PID_FILE.unlink(missing_ok=True)
        console.print("[yellow]服务已不在运行，PID 文件已清理。[/yellow]\n")


# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app()
