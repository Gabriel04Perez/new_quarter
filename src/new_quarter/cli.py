"""Command-line interface for new-quarter."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console
from rich.table import Table

from . import config as config_mod
from .config import Config, ConfigError
from .quarters import Quarter, QuarterError
from .scan import Course, human_size, scan

app = typer.Typer(
    help="Archive last quarter's class folders and set up this quarter's.",
    no_args_is_help=False,
    invoke_without_command=True,
    add_completion=False,
)
console = Console(highlight=False)
err = Console(stderr=True, highlight=False)


class State:
    config_path: Path | None = None


state = State()


def today() -> date:
    """Today's date. ``NEW_QUARTER_TODAY=2026-12-04`` pins it (for demos and tests)."""
    if pinned := os.environ.get("NEW_QUARTER_TODAY"):
        return date.fromisoformat(pinned)
    return date.today()


def load_config() -> Config:
    try:
        return config_mod.load(state.config_path)
    except ConfigError as e:
        fail(f"config: {e}")


def fail(message: str) -> NoReturn:
    err.print(f"[bold red]error:[/] {message}")
    raise typer.Exit(1)


def parse_quarter(text: str) -> Quarter:
    try:
        return Quarter.parse(text)
    except QuarterError as e:
        fail(str(e))


def tilde(path: Path) -> str:
    """Show a path with ``~`` for the home directory."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def current_quarter(cfg: Config) -> Quarter:
    return Quarter.from_date(today(), summer=cfg.summer_sessions)


@app.callback()
def main_callback(
    ctx: typer.Context,
    config: Annotated[
        Path | None,
        typer.Option(
            "--config",
            "-c",
            help="Config file to use (default: ~/.config/new-quarter/config.toml).",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Archive last quarter's class folders and set up this quarter's.

    Run with no command to see the status of your class folders.
    """
    state.config_path = config
    if ctx.invoked_subcommand is None:
        status(verbose=False)


@app.command()
def status(
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="List unsaved git work for every course."),
    ] = False,
) -> None:
    """Show each class folder, the quarter it's from, and anything unsaved."""
    cfg = load_config()
    now = current_quarter(cfg)
    if not cfg.classes_dir.is_dir():
        fail(f"classes folder {tilde(cfg.classes_dir)} does not exist")
    with console.status("Scanning class folders..."):
        courses, others = scan(cfg, today=today())

    console.print(
        f"[bold]Classes in {tilde(cfg.classes_dir)}[/]  ·  "
        f"current quarter: [bold cyan]{now}[/] ({now.code})"
    )
    if not courses:
        console.print("No course folders found.")
        return
    console.print(course_table(courses, now))

    if others:
        names = ", ".join(p.name for p in others)
        console.print(f"[dim]Not course folders (skipped): {names}[/]")

    old = [c for c in courses if c.quarter < now]
    shown = courses if verbose else old
    if any(c.repo_problems for c in shown):
        heading = "Unsaved git work" if verbose else "Unsaved git work in old courses"
        console.print(f"\n[bold]{heading}:[/]")
        print_repo_problems(shown)
    if old:
        s = "s" if len(old) != 1 else ""
        console.print(
            f"\n[yellow]{len(old)} course{s} from past quarters.[/] "
            f"Run [bold]new-quarter archive[/] to move them to "
            f"{tilde(cfg.archive_dir)}."
        )


def print_repo_problems(courses: list[Course]) -> None:
    for c in courses:
        for repo, problems in c.repo_problems:
            where = tilde(repo.path)
            console.print(f"  [red]•[/] {where}: {', '.join(problems)}")


def course_table(courses: list[Course], now: Quarter) -> Table:
    table = Table(box=None, pad_edge=False, header_style="bold")
    table.add_column("Course")
    table.add_column("Quarter")
    table.add_column("Guessed from", style="dim")
    table.add_column("Last change")
    table.add_column("Size", justify="right")
    table.add_column("Notes")
    for c in sorted(courses, key=lambda c: (c.quarter, c.name.lower())):
        is_old = c.quarter < now
        notes: list[str] = []
        if is_old:
            notes.append("[yellow]past quarter[/]")
        if n := len(c.repo_problems):
            notes.append(f"[red]{n} repo{'s' if n != 1 else ''} with unsaved work[/]")
        if c.cleanable_bytes:
            notes.append(f"[dim]{human_size(c.cleanable_bytes)} cleanable[/]")
        table.add_row(
            f"[yellow]{c.name}[/]" if is_old else f"[bold]{c.name}[/]",
            c.quarter.code,
            c.source,
            c.last_activity.strftime("%b %d, %Y") if c.last_activity else "-",
            human_size(c.size),
            ", ".join(notes),
        )
    return table


def main() -> None:
    app()
