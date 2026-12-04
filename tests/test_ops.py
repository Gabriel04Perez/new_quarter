import shutil
from datetime import date
from pathlib import Path

import pytest

from new_quarter import ops
from new_quarter.config import Config
from new_quarter.ops import Plan, PlanError
from new_quarter.quarters import Quarter, Term
from new_quarter.scan import MARKER, Course, read_marker, scan

TODAY = date(2026, 12, 4)
FA26 = Quarter(2026, Term.FA)
WI27 = Quarter(2027, Term.WI)


def scanned(cfg: Config) -> list[Course]:
    return scan(cfg, today=TODAY, check_git=False)[0]


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if not p.name.startswith("."))


def test_select_matches_loosely(desktop: Config) -> None:
    picked = ops.select(scanned(desktop), ["dsc 40b", "DSC20", "dsc20"])
    assert [c.name for c in picked] == ["DSC40B", "DSC20"]


def test_select_unknown_name(desktop: Config) -> None:
    with pytest.raises(PlanError, match="no course folder named DSC999"):
        ops.select(scanned(desktop), ["DSC999"])


def test_plan_archive_uses_each_course_quarter(desktop: Config) -> None:
    old = [c for c in scanned(desktop) if c.quarter < FA26]
    moves = ops.plan_archive(old, desktop)
    assert [(m.course.name, m.dst.relative_to(desktop.archive_dir)) for m in moves] == [
        ("DSC20", Path("2026-1 Winter/DSC20")),
        ("DSC40B", Path("2026-2 Spring/DSC40B")),
    ]


def test_plan_archive_quarter_override_and_format(desktop: Config) -> None:
    desktop.archive_name = "{code}"
    moves = ops.plan_archive(scanned(desktop), desktop, quarter=FA26)
    assert {m.dst.parent.name for m in moves} == {"FA26"}


def test_plan_archive_never_overwrites(desktop: Config) -> None:
    (desktop.archive_dir / "2026-1 Winter" / "DSC20").mkdir(parents=True)
    (desktop.archive_dir / "2026-1 Winter" / "DSC20 (2)").mkdir()
    [c] = ops.select(scanned(desktop), ["DSC20"])
    [move] = ops.plan_archive([c], desktop)
    assert move.dst.name == "DSC20 (3)"


def test_archive_then_undo_round_trip(desktop: Config) -> None:
    before = names(desktop.classes_dir)
    old = [c for c in scanned(desktop) if c.quarter < FA26]
    ops.execute(
        Plan(moves=ops.plan_archive(old, desktop)), desktop, "archive", today=TODAY
    )

    assert names(desktop.classes_dir) == [
        "DSC140a",
        "DSC190",
        "VSCode.app",
        "notes.txt",
    ]
    archived = desktop.archive_dir / "2026-2 Spring" / "DSC40B"
    assert (archived / "DSC40B_SP26_STARTERCODE" / "hw.py").exists()
    marker = read_marker(archived)
    assert marker["quarter"] == "SP26"
    assert marker["archived"] == "2026-12-04"

    entry, steps = ops.undo(desktop)
    assert entry is not None and entry.command == "archive"
    assert all(s.ok for s in steps)
    assert names(desktop.classes_dir) == before
    assert not (desktop.classes_dir / "DSC40B" / MARKER).exists()
    # The quarter folders we made are cleaned up again.
    assert names(desktop.archive_dir) == []
    assert ops.last_undoable(desktop) is None


def test_undo_restores_an_existing_marker(desktop: Config) -> None:
    folder = desktop.classes_dir / "DSC20"
    (folder / MARKER).write_text('quarter = "WI26"\ncourse = "DSC20"\n')
    [c] = ops.select(scanned(desktop), ["DSC20"])
    ops.execute(
        Plan(moves=ops.plan_archive([c], desktop)), desktop, "archive", today=TODAY
    )
    ops.undo(desktop)
    assert (folder / MARKER).read_text() == 'quarter = "WI26"\ncourse = "DSC20"\n'


def test_undo_wont_clobber_a_new_folder(desktop: Config) -> None:
    [c] = ops.select(scanned(desktop), ["DSC20"])
    ops.execute(
        Plan(moves=ops.plan_archive([c], desktop)), desktop, "archive", today=TODAY
    )
    (desktop.classes_dir / "DSC20").mkdir()  # something new took its place
    _, steps = ops.undo(desktop)
    assert [s.ok for s in steps] == [False]
    assert "already at" in steps[0].message
    assert (desktop.archive_dir / "2026-1 Winter" / "DSC20" / "HW").exists()


def test_undo_dry_run_changes_nothing(desktop: Config) -> None:
    [c] = ops.select(scanned(desktop), ["DSC20"])
    ops.execute(
        Plan(moves=ops.plan_archive([c], desktop)), desktop, "archive", today=TODAY
    )
    _, steps = ops.undo(desktop, dry_run=True)
    assert steps[0].ok
    assert not (desktop.classes_dir / "DSC20").exists()
    assert ops.last_undoable(desktop) is not None


def test_undo_goes_back_one_command_at_a_time(desktop: Config) -> None:
    for name in ("DSC20", "DSC40B"):
        [c] = ops.select(scanned(desktop), [name])
        ops.execute(
            Plan(moves=ops.plan_archive([c], desktop)), desktop, "archive", today=TODAY
        )
    ops.undo(desktop)
    assert (desktop.classes_dir / "DSC40B").exists()
    assert not (desktop.classes_dir / "DSC20").exists()
    ops.undo(desktop)
    assert (desktop.classes_dir / "DSC20").exists()
    assert ops.undo(desktop) == (None, [])


def test_clean_deletes_caches_and_is_reported(desktop: Config) -> None:
    [c] = ops.select(scanned(desktop), ["DSC140a"])
    plan = Plan(moves=ops.plan_archive([c], desktop, clean=True))
    assert plan.freed_bytes == 5000
    ops.execute(plan, desktop, "archive", today=TODAY)
    archived = desktop.archive_dir / "2026-5 Fall" / "DSC140a"
    assert (archived / "HW1.py").exists()
    assert not (archived / ".venv").exists()
    _, steps = ops.undo(desktop)
    assert [s.ok for s in steps] == [True, False]
    assert "can't restore" in steps[1].message


def test_partial_failure_is_still_logged(
    desktop: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = [c for c in scanned(desktop) if c.quarter < FA26]
    plan = Plan(moves=ops.plan_archive(old, desktop))
    real_move = shutil.move
    calls = []

    def flaky_move(src: str, dst: str) -> str:
        calls.append(src)
        if len(calls) == 2:
            raise PermissionError("disk said no")
        return str(real_move(src, dst))

    monkeypatch.setattr(shutil, "move", flaky_move)
    with pytest.raises(PermissionError):
        ops.execute(plan, desktop, "archive", today=TODAY)
    monkeypatch.setattr(shutil, "move", real_move)

    entry = ops.last_undoable(desktop)
    assert entry is not None and len(entry.actions) == 1
    ops.undo(desktop)
    assert (desktop.classes_dir / "DSC20").exists()
