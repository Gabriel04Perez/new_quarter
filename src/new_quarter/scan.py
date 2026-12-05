"""Scanning class folders: which quarter each one is from, how big it is, and
whether any git repos inside have work that hasn't been saved anywhere else."""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .config import Config
from .quarters import Quarter, QuarterError, quarter_hints

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10 has no tomllib; tomli is the same module, from PyPI.
    import tomli as tomllib

MARKER = ".new-quarter.toml"

# Files whose timestamps say nothing about when you last worked on a course.
_NOISE_FILES = {".DS_Store", "Icon\r", "desktop.ini", "Thumbs.db", MARKER}

# How deep to look for quarter codes in names. The course repo or starter-code
# folder that carries one is almost always right at the top.
_HINT_DEPTH = 2


@dataclass
class RepoStatus:
    """The state of one git repository inside a course folder."""

    path: Path
    changed: int = 0  # files with uncommitted changes (including untracked)
    unpushed: int | None = None  # commits ahead of upstream; None = no upstream
    has_remote: bool = False

    @property
    def problems(self) -> list[str]:
        out = []
        if self.changed:
            s = "s" if self.changed != 1 else ""
            out.append(f"{self.changed} uncommitted file{s}")
        if not self.has_remote:
            out.append("no remote")
        elif self.unpushed:
            s = "s" if self.unpushed != 1 else ""
            out.append(f"{self.unpushed} unpushed commit{s}")
        elif self.unpushed is None:
            out.append("branch not pushed")
        return out


@dataclass
class Course:
    """One course folder and everything we learned about it."""

    name: str
    path: Path
    quarter: Quarter
    source: str  # how the quarter was decided: marker, name, activity, folder
    last_activity: datetime | None
    size: int
    cleanable: list[tuple[Path, int]] = field(default_factory=list)
    repos: list[RepoStatus] = field(default_factory=list)

    @property
    def cleanable_bytes(self) -> int:
        return sum(size for _, size in self.cleanable)

    @property
    def repo_problems(self) -> list[tuple[RepoStatus, list[str]]]:
        return [(r, r.problems) for r in self.repos if r.problems]

    def weeks_idle(self, today: date) -> int:
        """Whole weeks since anything in the folder changed.

        The count starts no earlier than the first day of the course's
        quarter, so folders made over the break aren't idle in week 2.
        """
        since = self.quarter.start
        if self.last_activity is not None:
            since = max(since, self.last_activity.date())
        return max(0, (today - since).days // 7)


def normalize(name: str) -> str:
    """Compare course names loosely: ``dsc 40b`` matches ``DSC40B``."""
    return re.sub(r"[\s_\-]", "", name).lower()


def find_course_dirs(cfg: Config) -> tuple[list[Path], list[Path]]:
    """Split the folders in ``classes_dir`` into courses and everything else."""
    courses: list[Path] = []
    others: list[Path] = []
    if not cfg.classes_dir.is_dir():
        return courses, others
    archive = cfg.archive_dir.resolve()
    for entry in sorted(cfg.classes_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("."):
            continue
        if entry.resolve() == archive:
            continue
        (courses if cfg.is_course_name(entry.name) else others).append(entry)
    return courses, others


def read_marker(folder: Path) -> dict[str, object]:
    """Read a course's ``.new-quarter.toml``, or ``{}`` if it has none."""
    marker = folder / MARKER
    try:
        return tomllib.loads(marker.read_text())
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return {}


def marker_quarter(folder: Path) -> Quarter | None:
    value = read_marker(folder).get("quarter")
    if isinstance(value, str):
        try:
            return Quarter.parse(value)
        except QuarterError:
            return None
    return None


def scan_course(
    path: Path, cfg: Config, *, today: date | None = None, check_git: bool = True
) -> Course:
    """Walk one course folder once and gather everything about it."""
    today = today or date.today()
    clean_names = set(cfg.clean)
    newest = 0.0
    size = 0
    cleanable: list[tuple[Path, int]] = []
    repo_dirs: list[Path] = []
    hints: list[Quarter] = list(quarter_hints(path.name, today=today))

    for root, dirs, files in os.walk(path):
        here = Path(root)
        depth = len(here.relative_to(path).parts)
        if ".git" in dirs or ".git" in files:
            repo_dirs.append(here)
        keep = []
        for d in dirs:
            sub = here / d
            if d in clean_names:
                n = tree_size(sub)
                cleanable.append((sub, n))
                size += n
            elif d == ".git" or (here / d).is_symlink():
                size += tree_size(sub)
            else:
                keep.append(d)
                if depth < _HINT_DEPTH:
                    hints.extend(quarter_hints(d, today=today))
        dirs[:] = keep
        for f in files:
            try:
                st = os.lstat(here / f)
            except OSError:
                continue
            size += st.st_size
            if f not in _NOISE_FILES:
                newest = max(newest, st.st_mtime)
            if depth < _HINT_DEPTH:
                hints.extend(quarter_hints(f, today=today))

    last = datetime.fromtimestamp(newest) if newest else None
    quarter, source = _decide_quarter(path, cfg, hints, last)
    repos = [repo_status(r) for r in repo_dirs] if check_git else []
    return Course(
        name=path.name,
        path=path,
        quarter=quarter,
        source=source,
        last_activity=last,
        size=size,
        cleanable=cleanable,
        repos=repos,
    )


def _decide_quarter(
    path: Path, cfg: Config, hints: list[Quarter], last: datetime | None
) -> tuple[Quarter, str]:
    if (q := marker_quarter(path)) is not None:
        return q, "marker"
    if hints:
        return max(hints), "name"
    if last is not None:
        return Quarter.from_date(last.date(), summer=cfg.summer_sessions), "activity"
    # An empty folder: all we have is when the folder itself was made.
    made = datetime.fromtimestamp(path.stat().st_mtime).date()
    return Quarter.from_date(made, summer=cfg.summer_sessions), "folder"


def tree_size(path: Path) -> int:
    """Total size in bytes of the files under ``path`` (not following links)."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, f)).st_size
    return total


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "--no-optional-locks", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def repo_status(repo: Path) -> RepoStatus:
    """Check a repo for uncommitted changes and commits that aren't pushed."""
    status = RepoStatus(path=repo)
    if (r := _git(repo, "status", "--porcelain")) is not None and r.returncode == 0:
        status.changed = len([line for line in r.stdout.splitlines() if line])
    if (r := _git(repo, "remote")) is not None and r.returncode == 0:
        status.has_remote = bool(r.stdout.strip())
    r = _git(repo, "rev-list", "--count", "@{upstream}..HEAD")
    if r is not None and r.returncode == 0 and r.stdout.strip().isdigit():
        status.unpushed = int(r.stdout.strip())
    return status


def scan(
    cfg: Config, *, today: date | None = None, check_git: bool = True
) -> tuple[list[Course], list[Path]]:
    """Scan every course folder in ``classes_dir``."""
    dirs, others = find_course_dirs(cfg)
    courses = [scan_course(d, cfg, today=today, check_git=check_git) for d in dirs]
    return courses, others


def human_size(n: int) -> str:
    """Format a byte count like ``12.3 MB``.

    >>> human_size(0), human_size(2048), human_size(5_300_000)
    ('0 B', '2.0 KB', '5.3 MB')
    """
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    raise AssertionError("unreachable")
