"""Finding courses again once they're archived."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .quarters import Quarter
from .scan import MARKER, find_course_dirs, marker_quarter, normalize


@dataclass
class Hit:
    """A folder that matches a course name."""

    path: Path
    quarter: Quarter | None
    current: bool  # still in classes_dir, not archived


def _key(name: str) -> str:
    """Normalize a folder name, ignoring a " (2)"-style duplicate suffix."""
    return normalize(re.sub(r"\s*\(\d+\)$", "", name))


def _subdirs(folder: Path) -> list[Path]:
    try:
        return sorted(
            (p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        return []


def where(cfg: Config, query: str) -> list[Hit]:
    """Every folder for course ``query``, newest first.

    Looks in the classes folder and two levels into the archive, so it also
    finds courses you filed away by hand (like ``School/MATH 183``). Falls back
    to partial matches (``dsc40`` finds ``DSC40B``) when nothing matches exactly.
    """
    candidates: list[Hit] = []
    courses, _ = find_course_dirs(cfg)
    for path in courses:
        candidates.append(Hit(path, marker_quarter(path), current=True))
    for top in _subdirs(cfg.archive_dir):
        candidates.append(Hit(top, marker_quarter(top), current=False))
        for inner in _subdirs(top):
            candidates.append(Hit(inner, marker_quarter(inner), current=False))

    want = _key(query)
    hits = [h for h in candidates if _key(h.path.name) == want]
    if not hits and want:
        hits = [h for h in candidates if want in _key(h.path.name)]

    current = [h for h in hits if h.current]
    dated = sorted(
        ((h.quarter, h) for h in hits if not h.current and h.quarter is not None),
        key=lambda pair: pair[0],
        reverse=True,
    )
    undated = [h for h in hits if not h.current and h.quarter is None]
    return current + [h for _, h in dated] + undated


@dataclass
class QuarterFolder:
    path: Path
    quarter: Quarter | None
    courses: list[Path] = field(default_factory=list)


def archive_tree(cfg: Config) -> tuple[list[QuarterFolder], list[Path]]:
    """The archive's quarter folders (oldest first), and any other folders."""
    groups: list[QuarterFolder] = []
    others: list[Path] = []
    for folder in _subdirs(cfg.archive_dir):
        courses = [c for c in _subdirs(folder) if (c / MARKER).exists()]
        if not courses:
            others.append(folder)
            continue
        quarters = Counter(q for c in courses if (q := marker_quarter(c)))
        quarter = quarters.most_common(1)[0][0] if quarters else None
        groups.append(QuarterFolder(folder, quarter, _subdirs(folder)))
    groups.sort(key=_tree_order)
    return groups, others


def _tree_order(g: QuarterFolder) -> tuple[int, int, int, str]:
    if g.quarter is None:
        return (1, 0, 0, g.path.name)
    return (0, g.quarter.year, int(g.quarter.term), g.path.name)
