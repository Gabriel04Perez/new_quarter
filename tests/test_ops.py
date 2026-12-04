import shutil
from datetime import date
from pathlib import Path

import pytest
from conftest import touch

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


# --- create and rollover -----------------------------------------------------


def test_plan_create_skips_existing_and_duplicates(desktop: Config) -> None:
    creates, kept = ops.plan_create(
        desktop, WI27, ["DSC148", "dsc 190", "DSC148", "COGS 108"], scanned(desktop)
    )
    assert [c.name for c in creates] == ["DSC148", "COGS 108"]
    assert kept == ["dsc 190"]


@pytest.mark.parametrize("bad", ["", "../DSC148", ".DSC148", "Data Mining"])
def test_plan_create_rejects_bad_names(desktop: Config, bad: str) -> None:
    with pytest.raises(PlanError):
        ops.plan_create(desktop, WI27, [bad], [])


def test_create_uses_template_list(desktop: Config) -> None:
    desktop.template = ["hw", "notes/lectures"]
    creates, _ = ops.plan_create(desktop, WI27, ["DSC148"], [])
    ops.execute(Plan(creates=creates), desktop, "create", today=TODAY)
    folder = desktop.classes_dir / "DSC148"
    assert (folder / "hw").is_dir()
    assert (folder / "notes" / "lectures").is_dir()
    assert (folder / "COURSE.md").read_text().startswith("# DSC148 · Winter 2027")
    assert read_marker(folder) == {
        "course": "DSC148",
        "quarter": "WI27",
        "created": "2026-12-04",
    }


def test_create_from_template_dir_fills_placeholders(
    desktop: Config, tmp_path: Path
) -> None:
    template = tmp_path / "template"
    touch(template / "README.md", "2026-01-01", "{{course}} in {{quarter}} ({{code}})")
    touch(template / "hw" / "starter.py", "2026-01-01", "# {{course}} stays raw in .py")
    desktop.template_dir = template
    creates, _ = ops.plan_create(desktop, WI27, ["DSC148"], [])
    ops.execute(Plan(creates=creates), desktop, "create", today=TODAY)
    folder = desktop.classes_dir / "DSC148"
    assert (folder / "README.md").read_text() == "DSC148 in Winter 2027 (WI27)"
    assert (folder / "hw" / "starter.py").read_text() == "# {{course}} stays raw in .py"
    assert not (folder / "COURSE.md").exists()


def test_undo_create_keeps_folders_you_started_using(desktop: Config) -> None:
    creates, _ = ops.plan_create(desktop, WI27, ["DSC148", "DSC180A"], [])
    ops.execute(Plan(creates=creates), desktop, "create", today=TODAY)
    touch(desktop.classes_dir / "DSC180A" / "Notes" / "week1.md", "2027-01-06")
    _, steps = ops.undo(desktop)
    assert [s.ok for s in steps] == [False, True]
    assert not (desktop.classes_dir / "DSC148").exists()
    assert (desktop.classes_dir / "DSC180A" / "Notes" / "week1.md").exists()


def test_rollover_archives_everything_not_listed(desktop: Config) -> None:
    plan = ops.plan_rollover(desktop, WI27, ["DSC148", "DSC190"], scanned(desktop))
    assert sorted(m.course.name for m in plan.moves) == ["DSC140a", "DSC20", "DSC40B"]
    assert [c.name for c in plan.creates] == ["DSC148"]
    assert plan.kept == ["DSC190"]


def test_rollover_keep(desktop: Config) -> None:
    plan = ops.plan_rollover(
        desktop, WI27, ["DSC148"], scanned(desktop), keep=["dsc140a"]
    )
    assert "DSC140a" not in [m.course.name for m in plan.moves]
    assert plan.kept == ["DSC140a"]


def test_rollover_keep_typo_fails(desktop: Config) -> None:
    with pytest.raises(PlanError, match="DSC14O"):
        ops.plan_rollover(desktop, WI27, ["DSC148"], scanned(desktop), keep=["DSC14O"])


def test_rollover_then_undo(desktop: Config) -> None:
    before = names(desktop.classes_dir)
    plan = ops.plan_rollover(desktop, WI27, ["DSC148", "DSC190"], scanned(desktop))
    ops.execute(plan, desktop, "rollover WI27", today=TODAY)
    assert names(desktop.classes_dir) == ["DSC148", "DSC190", "VSCode.app", "notes.txt"]
    ops.undo(desktop)
    assert names(desktop.classes_dir) == before


def test_damaged_history_lines_are_skipped(desktop: Config) -> None:
    [c] = ops.select(scanned(desktop), ["DSC20"])
    ops.execute(
        Plan(moves=ops.plan_archive([c], desktop)), desktop, "archive", today=TODAY
    )
    with desktop.history_file.open("a") as f:
        f.write('{"id": "half-writt\n')
    entry = ops.last_undoable(desktop)
    assert entry is not None and entry.command == "archive"


def test_idle_courses_are_current_and_unchanged(desktop: Config) -> None:
    courses = scanned(desktop)
    # DSC20 and DSC40B are idle too, but they're from past quarters.
    assert [c.name for c in ops.idle_courses(courses, FA26, TODAY, 5)] == ["DSC140a"]
    assert ops.idle_courses(courses, FA26, TODAY, 10) == []
    assert ops.idle_courses(courses, FA26, TODAY, 0) == []
