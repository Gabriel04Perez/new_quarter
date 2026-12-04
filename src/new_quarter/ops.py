"""Planning and carrying out changes, and undoing them.

Nothing here touches the disk until ``execute`` runs. Every change it makes is
written to an append-only history file, so ``undo`` can put things back.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .config import Config
from .quarters import Quarter
from .scan import MARKER, Course, normalize
from .subjects import unknown_subject

# ---------------------------------------------------------------------------
# Plans


@dataclass
class Move:
    """Archive one course folder."""

    course: Course
    dst: Path
    quarter: Quarter
    clean: bool = False
    idle: bool = False  # a current course archive asked about, not a past one

    @property
    def src(self) -> Path:
        return self.course.path


@dataclass
class Create:
    """Make one new course folder."""

    name: str
    path: Path
    quarter: Quarter


@dataclass
class Plan:
    moves: list[Move] = field(default_factory=list)
    creates: list[Create] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.moves and not self.creates

    @property
    def freed_bytes(self) -> int:
        return sum(m.course.cleanable_bytes for m in self.moves if m.clean)


class PlanError(ValueError):
    """Raised when a request can't be turned into a plan."""


def select(courses: list[Course], names: list[str]) -> list[Course]:
    """Pick courses by loosely-matched name, failing on any unknown name."""
    by_name = {normalize(c.name): c for c in courses}
    picked: list[Course] = []
    missing: list[str] = []
    for name in names:
        if (c := by_name.get(normalize(name))) is None:
            missing.append(name)
        elif c not in picked:
            picked.append(c)
    if missing:
        known = ", ".join(c.name for c in courses) or "none"
        raise PlanError(f"no course folder named {', '.join(missing)} (found: {known})")
    return picked


def idle_courses(
    courses: list[Course], now: Quarter, today: date, weeks: int
) -> list[Course]:
    """Courses from ``now`` that haven't changed in ``weeks`` weeks, like a class
    you dropped. Past-quarter courses are left out, since they get archived
    anyway. ``weeks=0`` turns this off."""
    if weeks <= 0:
        return []
    return [c for c in courses if c.quarter >= now and c.weeks_idle(today) >= weeks]


def plan_archive(
    courses: list[Course],
    cfg: Config,
    *,
    quarter: Quarter | None = None,
    clean: bool = False,
    idle: bool = False,
) -> list[Move]:
    """Work out where each course goes: ``<archive>/<quarter>/<course>``."""
    moves: list[Move] = []
    taken: set[Path] = set()
    for c in sorted(courses, key=lambda c: (c.quarter, c.name.lower())):
        q = quarter or c.quarter
        dst = _free_path(
            cfg.archive_dir / q.folder_name(cfg.archive_name), c.name, taken
        )
        taken.add(dst)
        moves.append(Move(course=c, dst=dst, quarter=q, clean=clean, idle=idle))
    return moves


def _free_path(parent: Path, name: str, taken: set[Path]) -> Path:
    """``parent/name``, or ``parent/name (2)`` etc. if that's already used."""
    dst = parent / name
    n = 2
    while dst.exists() or dst in taken:
        dst = parent / f"{name} ({n})"
        n += 1
    return dst


def plan_create(
    cfg: Config, quarter: Quarter, names: list[str], existing: list[Course]
) -> tuple[list[Create], list[str]]:
    """New course folders for ``names``, skipping ones that already exist."""
    have = {normalize(c.name) for c in existing}
    creates: list[Create] = []
    kept: list[str] = []
    seen: set[str] = set()
    for name in names:
        name = name.strip()
        key = normalize(name)
        if not name or "/" in name or name.startswith("."):
            raise PlanError(f"{name!r} is not a usable folder name")
        if not cfg.is_course_name(name):
            if code := unknown_subject(cfg.course_pattern, name):
                raise PlanError(
                    f"{code} isn't a UCSD subject code, so new-quarter wouldn't "
                    f"recognize {name!r} as a course. If it's a new code, add it "
                    "to course_pattern in your config."
                )
            raise PlanError(
                f"{name!r} doesn't look like a course name, so new-quarter "
                "wouldn't recognize the folder later. Use a name like DSC148 "
                "or 'COGS 108', or change course_pattern in your config."
            )
        if key in seen:
            continue
        seen.add(key)
        if key in have or (cfg.classes_dir / name).exists():
            kept.append(name)
            continue
        creates.append(Create(name=name, path=cfg.classes_dir / name, quarter=quarter))
    return creates, kept


def plan_rollover(
    cfg: Config,
    quarter: Quarter,
    names: list[str],
    courses: list[Course],
    *,
    keep: list[str] | None = None,
    clean: bool = False,
) -> Plan:
    """Archive every course not in ``names`` (or ``keep``), create the rest."""
    creates, kept = plan_create(cfg, quarter, names, courses)
    staying = {normalize(n) for n in [*names, *(keep or [])]}
    if keep:
        select(courses, keep)  # fail loudly on a typo
    leaving = [c for c in courses if normalize(c.name) not in staying]
    kept_names = [c.name for c in courses if normalize(c.name) in staying]
    kept_names += [n for n in kept if normalize(n) not in map(normalize, kept_names)]
    moves = plan_archive(leaving, cfg, clean=clean)
    return Plan(moves=moves, creates=creates, kept=kept_names)


# ---------------------------------------------------------------------------
# Course folder contents

COURSE_MD = """\
# {course} · {quarter}

| | |
|---|---|
| Course website | |
| Canvas | |
| Gradescope | |
| Discussion (Ed / Campuswire / Piazza) | |
| Instructor | |
| Office hours | |

## Grading

| Component | Weight |
|---|---|
| | |

## Notes
"""

_FILL_SUFFIXES = {".md", ".txt"}


def marker_text(fields: dict[str, str]) -> str:
    lines = [
        "# Written by new-quarter to remember which quarter this course is",
        "# from. It's safe to edit or delete.",
    ]
    lines += [f"{k} = {json.dumps(v)}" for k, v in fields.items()]
    return "\n".join(lines) + "\n"


def build_course(create: Create, cfg: Config, today: date) -> None:
    """Make the folder for a new course, from the template."""
    path = create.path
    values = {
        "course": create.name,
        "quarter": str(create.quarter),
        "code": create.quarter.code,
    }
    if cfg.template_dir is not None:
        if not cfg.template_dir.is_dir():
            raise FileNotFoundError(f"template_dir {cfg.template_dir} does not exist")
        shutil.copytree(cfg.template_dir, path, symlinks=True)
        for f in path.rglob("*"):
            if f.is_file() and not f.is_symlink() and f.suffix in _FILL_SUFFIXES:
                text = f.read_text(errors="replace")
                for key, value in values.items():
                    text = text.replace("{{" + key + "}}", value)
                f.write_text(text)
    else:
        path.mkdir(parents=True)
        for sub in cfg.template:
            (path / sub).mkdir(parents=True, exist_ok=True)
        (path / "COURSE.md").write_text(COURSE_MD.format(**values))
    (path / MARKER).write_text(
        marker_text(
            {
                "course": create.name,
                "quarter": create.quarter.code,
                "created": today.isoformat(),
            }
        )
    )


def _fingerprint(folder: Path) -> dict[str, str]:
    """Hash of every file under ``folder``, keyed by relative path."""
    out = {}
    for f in sorted(folder.rglob("*")):
        if f.is_file() and not f.is_symlink():
            out[str(f.relative_to(folder))] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


# ---------------------------------------------------------------------------
# Doing it, and the history that makes undo possible


@dataclass
class Entry:
    """One run of a command that changed something."""

    id: str
    time: str
    command: str
    actions: list[dict[str, Any]] = field(default_factory=list)
    undone: str | None = None

    @classmethod
    def start(cls, command: str) -> Entry:
        return cls(id=uuid.uuid4().hex[:12], time=_now(), command=command)

    def to_json(self) -> str:
        return json.dumps(
            {
                "id": self.id,
                "time": self.time,
                "command": self.command,
                "actions": self.actions,
                "undone": self.undone,
            }
        )

    @classmethod
    def from_json(cls, line: str) -> Entry:
        d = json.loads(line)
        return cls(
            id=d["id"],
            time=d.get("time", d["id"]),
            command=d["command"],
            actions=d["actions"],
            undone=d["undone"],
        )


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def read_history(cfg: Config) -> list[Entry]:
    try:
        lines = cfg.history_file.read_text().splitlines()
    except FileNotFoundError:
        return []
    entries = []
    for line in lines:
        # A damaged line (say, from a crash mid-write) shouldn't block undoing
        # everything else, so skip anything we can't read.
        try:
            entries.append(Entry.from_json(line))
        except (ValueError, KeyError, TypeError):
            continue
    return entries


def _write_history(cfg: Config, entries: list[Entry]) -> None:
    cfg.history_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg.history_file.with_suffix(".tmp")
    tmp.write_text("".join(e.to_json() + "\n" for e in entries))
    os.replace(tmp, cfg.history_file)


def _append_history(cfg: Config, entry: Entry) -> None:
    cfg.history_file.parent.mkdir(parents=True, exist_ok=True)
    with cfg.history_file.open("a") as f:
        f.write(entry.to_json() + "\n")


def execute(
    plan: Plan,
    cfg: Config,
    command: str,
    *,
    today: date | None = None,
) -> Entry:
    """Carry out a plan, logging each step as it succeeds.

    If something fails halfway, the steps that did happen are still logged, so
    ``undo`` can reverse them.
    """
    today = today or date.today()
    entry = Entry.start(command)
    try:
        for move in plan.moves:
            if move.clean:
                for path, size in move.course.cleanable:
                    if path.exists():
                        shutil.rmtree(path)
                        entry.actions.append(
                            {
                                "type": "clean",
                                "path": str(path),
                                "bytes": size,
                                "idle": move.idle,
                            }
                        )
            old_marker_file = move.src / MARKER
            old_marker = (
                old_marker_file.read_text() if old_marker_file.exists() else None
            )
            parent_existed = move.dst.parent.exists()
            move.dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(move.src), str(move.dst))
            # Log the move before anything else can fail, so undo always
            # knows about it.
            entry.actions.append(
                {
                    "type": "move",
                    "src": str(move.src),
                    "dst": str(move.dst),
                    "made_parent": not parent_existed,
                    "old_marker": old_marker,
                    "idle": move.idle,
                }
            )
            (move.dst / MARKER).write_text(
                marker_text(
                    {
                        "course": move.course.name,
                        "quarter": move.quarter.code,
                        "archived": today.isoformat(),
                        "archived_from": str(move.src),
                    }
                )
            )
        for create in plan.creates:
            build_course(create, cfg, today)
            entry.actions.append(
                {
                    "type": "create",
                    "path": str(create.path),
                    "files": _fingerprint(create.path),
                }
            )
    finally:
        if entry.actions:
            _append_history(cfg, entry)
    return entry


@dataclass
class UndoStep:
    ok: bool
    message: str


def last_undoable(cfg: Config) -> Entry | None:
    for entry in reversed(read_history(cfg)):
        if entry.undone is None:
            return entry
    return None


def _pending(entry: Entry, idle: bool | None) -> list[int]:
    """Indexes of the entry's actions not undone yet. ``idle=True`` keeps just
    the current courses archive asked about, ``False`` everything else, and
    ``None`` all of them."""
    return [
        i
        for i, a in enumerate(entry.actions)
        if not a.get("undone") and (idle is None or a.get("idle", False) == idle)
    ]


def has_pending(entry: Entry, *, idle: bool) -> bool:
    return bool(_pending(entry, idle))


def undo(
    cfg: Config,
    *,
    dry_run: bool = False,
    show: Callable[[Path], str] = str,
    idle: bool | None = None,
) -> tuple[Entry | None, list[UndoStep]]:
    """Reverse the most recent command that hasn't been undone yet.

    ``idle`` undoes just one part of an archive (see ``_pending``). The other
    part stays undoable, so the next undo offers it again. ``show`` formats
    paths for the returned messages.
    """
    entry = last_undoable(cfg)
    if entry is None:
        return None, []
    picked = _pending(entry, idle)
    steps = [
        _undo_action(entry.actions[i], dry_run=dry_run, show=show)
        for i in reversed(picked)
    ]
    if not dry_run:
        stamp = _now()
        entries = read_history(cfg)
        for e in entries:
            if e.id == entry.id and e.undone is None:
                for i in picked:
                    e.actions[i]["undone"] = stamp
                if not _pending(e, None):
                    e.undone = stamp
        _write_history(cfg, entries)
    return entry, steps


def _undo_action(
    action: dict[str, Any], *, dry_run: bool, show: Callable[[Path], str]
) -> UndoStep:
    kind = action["type"]
    if kind == "move":
        src, dst = Path(action["src"]), Path(action["dst"])
        if not dst.exists():
            return UndoStep(
                False, f"{show(dst)} is gone (moved or deleted since); skipped"
            )
        if src.exists():
            return UndoStep(
                False, f"something is already at {show(src)}; left {show(dst)} alone"
            )
        if not dry_run:
            marker = dst / MARKER
            if action.get("old_marker") is None:
                marker.unlink(missing_ok=True)
            else:
                marker.write_text(action["old_marker"])
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(src))
            if action.get("made_parent") and not any(dst.parent.iterdir()):
                dst.parent.rmdir()
        return UndoStep(True, f"move {src.name} back to {show(src.parent)}")
    if kind == "create":
        path = Path(action["path"])
        if not path.exists():
            return UndoStep(True, f"{show(path)} is already gone")
        if _fingerprint(path) != action["files"]:
            return UndoStep(
                False,
                f"{show(path)} has new or changed files since it was made; left it alone",
            )
        if not dry_run:
            shutil.rmtree(path)
        return UndoStep(True, f"remove {show(path)} (nothing in it changed)")
    if kind == "clean":
        return UndoStep(
            False,
            f"can't restore the deleted {show(Path(action['path']))} "
            "(rebuild it, e.g. with uv sync)",
        )
    return UndoStep(False, f"unknown action {kind!r}; skipped")
