"""Command-line interface for new-quarter."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console
from rich.table import Table
from rich.tree import Tree
from typer.core import TyperGroup

from . import config as config_mod
from . import lookup, ops
from .config import Config, ConfigError
from .ops import Plan, PlanError
from .quarters import Quarter, QuarterError
from .scan import Course, find_course_dirs, human_size, scan

app = typer.Typer(
    help="Archive last quarter's class folders and set up this quarter's.",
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


def relative(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return tilde(path)


def current_quarter(cfg: Config, courses: list[Course] | None = None) -> Quarter:
    """The quarter we're in by the calendar, or a later one you've already
    started (by running ``create`` or ``rollover`` during the break)."""
    by_date = Quarter.from_date(today(), summer=cfg.summer_sessions)
    started = [c.quarter for c in courses or [] if c.source == "marker"]
    return max([by_date, *started])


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
    if not cfg.classes_dir.is_dir():
        fail(f"classes folder {tilde(cfg.classes_dir)} does not exist")
    with console.status("Scanning class folders..."):
        courses, others = scan(cfg, today=today())
    now = current_quarter(cfg, courses)
    idle = ops.idle_courses(courses, now, today(), cfg.idle_weeks)

    console.print(
        f"[bold]Classes in {tilde(cfg.classes_dir)}[/]  ·  "
        f"current quarter: [bold cyan]{now}[/] ({now.code})"
    )
    if not courses:
        console.print("No course folders found.")
        return
    console.print(course_table(courses, now, idle))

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
            f"Run [bold]new-quarter archive[/] to move {'them' if s else 'it'} to "
            f"{tilde(cfg.archive_dir)}."
        )
    if idle:
        it = "them" if len(idle) != 1 else "it"
        console.print(
            f"\n[yellow]No changes in {cfg.idle_weeks}+ weeks:[/] "
            f"{', '.join(c.name for c in idle)}. "
            f"[bold]new-quarter archive[/] will ask whether to archive {it}."
        )


def print_repo_problems(courses: list[Course]) -> None:
    for c in courses:
        for repo, problems in c.repo_problems:
            where = tilde(repo.path)
            console.print(f"  [red]•[/] {where}: {', '.join(problems)}")


def course_table(courses: list[Course], now: Quarter, idle: list[Course]) -> Table:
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
        elif c in idle:
            notes.append(f"[yellow]no changes in {c.weeks_idle(today())} weeks[/]")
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


# ---------------------------------------------------------------------------
# Shared options and plan display

DryRun = Annotated[
    bool,
    typer.Option("--dry-run", "-n", help="Show what would happen, change nothing."),
]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Don't ask for confirmation.")]
Clean = Annotated[
    bool,
    typer.Option(
        "--clean",
        help="Delete rebuildable folders (.venv, __pycache__, ...) before archiving.",
    ),
]


def scan_or_fail(cfg: Config) -> list[Course]:
    if not cfg.classes_dir.is_dir():
        fail(f"classes folder {tilde(cfg.classes_dir)} does not exist")
    with console.status("Scanning class folders..."):
        courses, _ = scan(cfg, today=today())
    return courses


def show_plan(plan: Plan, cfg: Config) -> None:
    table = Table(box=None, pad_edge=False, show_header=False)
    for _ in range(4):
        table.add_column()
    for m in plan.moves:
        n = len(m.course.repo_problems)
        note = f"[red]{n} repo{'s' if n != 1 else ''} unsaved[/]" if n else ""
        table.add_row(
            "[yellow]archive[/]",
            f"[bold]{m.course.name}[/] [dim]{m.quarter.code}[/]",
            f"→ {relative(m.dst, cfg.archive_dir)}",
            note,
        )
    for c in plan.creates:
        table.add_row(
            "[green]create[/]",
            f"[bold]{c.name}[/] [dim]{c.quarter.code}[/]",
            f"→ {relative(c.path, cfg.classes_dir)}",
            "",
        )
    for name in plan.kept:
        table.add_row("[cyan]keep[/]", f"[bold]{name}[/]", "", "")
    heads = []
    if plan.moves:
        heads.append(f"archive to [bold]{tilde(cfg.archive_dir)}[/]")
    if plan.creates:
        heads.append(f"create in [bold]{tilde(cfg.classes_dir)}[/]")
    console.print(f"Plan ({', '.join(heads)}):" if heads else "Plan:")
    console.print(table)

    if plan.freed_bytes:
        console.print(
            f"\n--clean deletes {human_size(plan.freed_bytes)} of rebuildable folders "
            f"({', '.join(sorted({p.name for m in plan.moves for p, _ in m.course.cleanable}))})."
        )
    risky = [m.course for m in plan.moves if m.course.repo_problems]
    if risky:
        console.print(
            "\n[bold red]Heads up:[/] these repos have work that isn't pushed "
            "anywhere. Archiving keeps it, but you may want to push first."
        )
        print_repo_problems(risky)


def confirm_and_run(
    plan: Plan, cfg: Config, command: str, *, dry_run: bool, yes: bool
) -> None:
    if plan.empty:
        console.print("Nothing to do.")
        return
    show_plan(plan, cfg)
    if dry_run:
        console.print("\n[dim]Dry run: nothing was changed.[/]")
        return
    if not yes:
        go_ahead_or_exit()
    run_plan(plan, cfg, command)


def go_ahead_or_exit() -> None:
    if not typer.confirm("\nGo ahead?", default=False):
        console.print("Cancelled. Nothing was changed.")
        raise typer.Exit(1)


def run_plan(plan: Plan, cfg: Config, command: str) -> None:
    """Carry out a plan as one step, so one ``undo`` reverses all of it."""
    try:
        ops.execute(plan, cfg, command, today=today())
    except OSError as e:
        fail(
            f"{e}\nSteps that finished are logged; run `new-quarter undo` to reverse them."
        )
    done = []
    if plan.moves:
        done.append(f"archived {len(plan.moves)}")
    if plan.creates:
        done.append(f"created {len(plan.creates)}")
    console.print(
        f"\n[bold green]Done:[/] {' and '.join(done)} course folder"
        f"{'s' if len(plan.moves) + len(plan.creates) != 1 else ''}. "
        "Changed your mind? Run [bold]new-quarter undo[/]."
    )


# ---------------------------------------------------------------------------
# Commands that change things


@app.command()
def archive(
    courses: Annotated[
        list[str] | None,
        typer.Argument(
            help="Courses to archive. Default: every course from a past quarter.",
            show_default=False,
        ),
    ] = None,
    all_: Annotated[
        bool,
        typer.Option("--all", help="Archive every course folder, even current ones."),
    ] = False,
    quarter: Annotated[
        str | None,
        typer.Option(
            "--quarter",
            "-q",
            help="File them under this quarter instead of the guessed one (e.g. SP26).",
            show_default=False,
        ),
    ] = None,
    clean: Clean = False,
    dry_run: DryRun = False,
    yes: Yes = False,
) -> None:
    """Move old course folders into the archive, sorted by quarter."""
    cfg = load_config()
    override = parse_quarter(quarter) if quarter else None
    found = scan_or_fail(cfg)
    if not found:
        console.print(f"No course folders in {tilde(cfg.classes_dir)}.")
        return
    now = current_quarter(cfg, found)
    if courses or all_:
        try:
            chosen = ops.select(found, courses) if courses else found
        except PlanError as e:
            fail(str(e))
        plan = Plan(moves=ops.plan_archive(chosen, cfg, quarter=override, clean=clean))
        confirm_and_run(plan, cfg, "archive", dry_run=dry_run, yes=yes)
        return

    # Past-quarter courses first, just as if idle courses didn't exist. Then
    # ask about current courses that haven't changed in a while. Nothing moves
    # until all the answers are in, so one `undo` puts everything back.
    past = [c for c in found if c.quarter < now]
    idle = ops.idle_courses(found, now, today(), cfg.idle_weeks)
    plan = Plan(moves=ops.plan_archive(past, cfg, quarter=override, clean=clean))
    if past:
        show_plan(plan, cfg)
        if not dry_run and not yes:
            go_ahead_or_exit()
    else:
        console.print(
            f"Every course folder is from this quarter ({now.code}). "
            "Name courses to archive them anyway, or use --all."
        )
        if not idle:
            return
    picked = ask_about_idle(idle, clean=clean, dry_run=dry_run, yes=yes)
    plan.moves += ops.plan_archive(
        picked, cfg, quarter=override, clean=clean, idle=True
    )
    if dry_run:
        console.print("\n[dim]Dry run: nothing was changed.[/]")
    elif plan.empty:
        console.print("Nothing was changed.")
    else:
        run_plan(plan, cfg, "archive")


def ask_about_idle(
    courses: list[Course], *, clean: bool, dry_run: bool, yes: bool
) -> list[Course]:
    """Ask about each current course that hasn't changed in a while, and
    return the ones to archive. ``--yes`` and ``--dry-run`` only list them."""
    if not courses:
        return []
    day = today()
    listed = ", ".join(f"{c.name} ({c.weeks_idle(day)} weeks)" for c in courses)
    if dry_run:
        console.print(
            f"\n[dim]No recent changes, so archive will ask about: {listed}[/]"
        )
        return []
    if yes:
        it = "them" if len(courses) != 1 else "it"
        console.print(
            f"\n[dim]Left in place, though unchanged for a while: {listed}. "
            f"Run without --yes to be asked about {it}.[/]"
        )
        return []
    console.print()
    picked = []
    for c in courses:
        # What the plan table would have warned about, had it been in the plan.
        notes = []
        if n := len(c.repo_problems):
            notes.append(f"{n} repo{'s' if n != 1 else ''} with unsaved work")
        if clean and c.cleanable_bytes:
            notes.append(f"--clean deletes {human_size(c.cleanable_bytes)}")
        extra = f" ({', '.join(notes)})" if notes else ""
        question = (
            f"{c.name} is from {c.quarter.code}, but nothing in it has changed "
            f"in {c.weeks_idle(day)} weeks{extra}. Archive it?"
        )
        if typer.confirm(question, default=False):
            picked.append(c)
    return picked


QuarterArg = Annotated[
    str,
    typer.Argument(
        help="The new quarter, e.g. WI27, SP27, 'Fall 2027'.", show_default=False
    ),
]
CoursesArg = Annotated[
    list[str],
    typer.Argument(
        help="This quarter's courses, e.g. DSC148 DSC180A.", show_default=False
    ),
]


@app.command()
def create(quarter: QuarterArg, courses: CoursesArg, dry_run: DryRun = False) -> None:
    """Make folders for new courses from your template."""
    cfg = load_config()
    q = parse_quarter(quarter)
    found = scan_or_fail(cfg)
    try:
        creates, kept = ops.plan_create(cfg, q, courses, found)
    except PlanError as e:
        fail(str(e))
    plan = Plan(creates=creates, kept=kept)
    # Making empty folders is easy to undo, so don't ask first.
    confirm_and_run(plan, cfg, "create", dry_run=dry_run, yes=True)


@app.command()
def rollover(
    quarter: QuarterArg,
    courses: CoursesArg,
    keep: Annotated[
        list[str] | None,
        typer.Option(
            "--keep",
            "-k",
            help="Leave this course where it is too (repeatable), e.g. an incomplete.",
            show_default=False,
        ),
    ] = None,
    clean: Clean = False,
    dry_run: DryRun = False,
    yes: Yes = False,
) -> None:
    """Start a new quarter: archive every course not listed, create the new ones.

    Courses you list that already have a folder (like a two-quarter sequence)
    stay where they are.
    """
    cfg = load_config()
    q = parse_quarter(quarter)
    found = scan_or_fail(cfg)
    now = current_quarter(cfg, found)
    if q < now:
        fail(
            f"{q} is before the current quarter ({now}); did you mean {now.next().code}?"
        )
    try:
        plan = ops.plan_rollover(cfg, q, courses, found, keep=keep, clean=clean)
    except PlanError as e:
        fail(str(e))
    console.print(f"Rolling over to [bold cyan]{q}[/] ({q.code}).\n")
    confirm_and_run(plan, cfg, f"rollover {q.code}", dry_run=dry_run, yes=yes)


# How undo describes the current courses archive asked about.
IDLE_PART = "courses you chose to archive because nothing in them had changed in weeks"


@app.command()
def undo(dry_run: DryRun = False, yes: Yes = False) -> None:
    """Undo the last archive, create, or rollover.

    If an archive also moved current courses you said yes to (ones with no
    recent changes), it asks about those separately from the past-quarter ones.
    """
    cfg = load_config()
    entry = ops.last_undoable(cfg)
    if entry is None:
        console.print("Nothing to undo.")
        return
    past = ops.has_pending(entry, idle=False)
    idle = ops.has_pending(entry, idle=True)
    if not (past and idle):
        title = f" ({IDLE_PART})" if idle else ""
        console.print(f"Undo [bold]{entry.command}[/] from {entry.time}{title}:")
        print_undo_preview(cfg)
        if dry_run:
            console.print("\n[dim]Dry run: nothing was changed.[/]")
            return
        if not yes:
            go_ahead_or_exit()
        _, steps = ops.undo(cfg, show=tilde)
        report_undo(steps)
        return

    console.print(f"Undo [bold]{entry.command}[/] from {entry.time}, in two parts.")
    answers: list[bool] = []
    for n, (part_is_idle, title) in enumerate(
        [(False, "Courses from past quarters"), (True, IDLE_PART.capitalize())], 1
    ):
        console.print(f"\n{n}. {title}:")
        print_undo_preview(cfg, idle=part_is_idle)
        if not dry_run:
            answers.append(yes or typer.confirm("Undo these?", default=False))
    if dry_run:
        console.print("\n[dim]Dry run: nothing was changed.[/]")
        return
    if not any(answers):
        console.print("Cancelled. Nothing was changed.")
        raise typer.Exit(1)
    # Both parts, or just the one that got a yes.
    which = None if all(answers) else answers[1]
    _, steps = ops.undo(cfg, show=tilde, idle=which)
    report_undo(steps)
    if which is not None:
        console.print(
            "[dim]The other part stays archived; "
            "new-quarter undo will offer it again.[/]"
        )


def print_undo_preview(cfg: Config, *, idle: bool | None = None) -> None:
    _, preview = ops.undo(cfg, dry_run=True, show=tilde, idle=idle)
    for step in preview:
        mark = "[green]•[/]" if step.ok else "[yellow]![/]"
        console.print(f"  {mark} {step.message}")


def report_undo(steps: list[ops.UndoStep]) -> None:
    problems = [s for s in steps if not s.ok]
    if problems:
        console.print(
            f"\n[yellow]Undone, except {len(problems)} step(s) noted above.[/]"
        )
    else:
        console.print("\n[bold green]Undone.[/]")


# ---------------------------------------------------------------------------
# Finding things and setting up


@app.command()
def where(
    course: Annotated[
        str, typer.Argument(help="Course name, e.g. dsc40b.", show_default=False)
    ],
    all_: Annotated[
        bool, typer.Option("--all", "-a", help="List every match.")
    ] = False,
) -> None:
    """Print the path to a course folder, current or archived.

    Handy with cd: cd "$(new-quarter where dsc40b)"
    """
    cfg = load_config()
    hits = lookup.where(cfg, course)
    if not hits:
        fail(
            f"no folder for {course!r} in {tilde(cfg.classes_dir)} or {tilde(cfg.archive_dir)}"
        )
    if not all_:
        typer.echo(str(hits[0].path))
        return
    for hit in hits:
        typer.echo(str(hit.path))


@app.command()
def tree() -> None:
    """Show the archive: every quarter and the courses filed under it."""
    cfg = load_config()
    groups, others = lookup.archive_tree(cfg)
    if not groups:
        console.print(f"Nothing archived in {tilde(cfg.archive_dir)} yet.")
    else:
        root = Tree(f"[bold]{tilde(cfg.archive_dir)}[/]")
        for g in groups:
            label = f"[bold cyan]{g.path.name}[/]"
            if g.quarter and g.quarter.code not in g.path.name:
                label += f" [dim]{g.quarter.code}[/]"
            branch = root.add(label)
            for c in g.courses:
                branch.add(c.name)
        console.print(root)
    if others:
        console.print(f"[dim]Other folders: {', '.join(p.name for p in others)}[/]")


@app.command()
def init(
    classes_dir: Annotated[
        Path,
        typer.Option(help="Folder your current classes live in.", show_default=False),
    ] = Path("~/Desktop"),
    archive_dir: Annotated[
        Path,
        typer.Option(help="Folder to archive old classes into.", show_default=False),
    ] = Path("~/Documents/School"),
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite an existing config.")
    ] = False,
) -> None:
    """Write a config file you can then edit (defaults: ~/Desktop, ~/Documents/School)."""
    path = config_mod.config_path(state.config_path)
    if path.exists() and not force:
        fail(f"{tilde(path)} already exists (use --force to overwrite)")
    cfg = Config(
        classes_dir=classes_dir.expanduser(), archive_dir=archive_dir.expanduser()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config_mod.render(cfg))
    console.print(f"Wrote [bold]{tilde(path)}[/].")

    courses, others = find_course_dirs(cfg)
    if not cfg.classes_dir.is_dir():
        console.print(f"[yellow]{tilde(cfg.classes_dir)} doesn't exist yet.[/]")
        return
    console.print(
        f"\nIn {tilde(cfg.classes_dir)}, these look like courses: "
        f"{', '.join(p.name for p in courses) or 'none'}"
    )
    if others:
        console.print(f"[dim]and these don't: {', '.join(p.name for p in others)}[/]")
    console.print(
        "\nIf that's wrong, edit course_pattern or ignore in the config. "
        "Then run [bold]new-quarter[/] to see where everything stands."
    )


@app.command("help")
def help_(
    ctx: typer.Context,
    command: Annotated[
        str | None,
        typer.Argument(help="A command to explain, e.g. archive.", show_default=False),
    ] = None,
) -> None:
    """List every command, or show one command's arguments and options."""
    # The same text as --help, so the list never drifts from the real commands.
    group = ctx.parent
    assert group is not None
    commands = group.command
    assert isinstance(commands, TyperGroup)
    if command is None:
        typer.echo(group.get_help())
        return
    sub = commands.get_command(group, command)
    if sub is None:
        names = ", ".join(commands.list_commands(group))
        fail(f"there's no {command!r} command. The commands are: {names}.")
    typer.echo(sub.get_help(typer.Context(sub, parent=group, info_name=command)))


def main() -> None:
    app()
