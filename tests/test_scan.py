from datetime import date, datetime
from pathlib import Path

from conftest import git, touch

from new_quarter.config import Config
from new_quarter.quarters import Quarter, Term
from new_quarter.scan import (
    MARKER,
    Course,
    find_course_dirs,
    normalize,
    repo_status,
    scan,
    scan_course,
    tree_size,
)

TODAY = date(2026, 12, 4)


def test_find_course_dirs_splits_courses_from_clutter(desktop: Config) -> None:
    courses, others = find_course_dirs(desktop)
    assert [p.name for p in courses] == ["DSC140a", "DSC190", "DSC20", "DSC40B"]
    assert [p.name for p in others] == ["VSCode.app"]


def test_missing_classes_dir(tmp_path: Path) -> None:
    cfg = Config(classes_dir=tmp_path / "nope", archive_dir=tmp_path / "a")
    assert find_course_dirs(cfg) == ([], [])


def test_quarter_from_last_activity(desktop: Config) -> None:
    course = scan_course(desktop.classes_dir / "DSC20", desktop, today=TODAY)
    assert course.quarter == Quarter(2026, Term.WI)
    assert course.source == "activity"
    assert course.last_activity is not None
    assert course.last_activity.date() == date(2026, 3, 15)


def test_name_hint_beats_activity(desktop: Config) -> None:
    # Touched in December, but the starter code says Spring 2026.
    course = scan_course(desktop.classes_dir / "DSC40B", desktop, today=TODAY)
    assert course.quarter == Quarter(2026, Term.SP)
    assert course.source == "name"


def test_marker_beats_everything(desktop: Config) -> None:
    folder = desktop.classes_dir / "DSC40B"
    (folder / MARKER).write_text('quarter = "WI27"\n')
    course = scan_course(folder, desktop, today=TODAY)
    assert course.quarter == Quarter(2027, Term.WI)
    assert course.source == "marker"


def test_bad_marker_is_ignored(desktop: Config) -> None:
    folder = desktop.classes_dir / "DSC20"
    (folder / MARKER).write_text('quarter = "someday"\n')
    assert scan_course(folder, desktop, today=TODAY).source == "activity"


def test_noise_files_dont_count_as_activity(desktop: Config) -> None:
    folder = desktop.classes_dir / "DSC20"
    touch(folder / ".DS_Store", "2026-12-04")
    course = scan_course(folder, desktop, today=TODAY)
    assert course.quarter == Quarter(2026, Term.WI)


def test_venv_is_cleanable_and_ignored_for_activity(desktop: Config) -> None:
    folder = desktop.classes_dir / "DSC140a"
    touch(folder / ".venv" / "newer.py", "2026-12-04")
    course = scan_course(folder, desktop, today=TODAY)
    assert course.last_activity is not None
    assert course.last_activity.date() == date(2026, 10, 2)
    assert [p.name for p, _ in course.cleanable] == [".venv"]
    assert course.cleanable_bytes == 5001
    assert course.size == 5001 + len("x")


def test_summer_activity_counts_as_spring_by_default(cfg: Config) -> None:
    touch(cfg.classes_dir / "DSC80" / "project.py", "2026-07-15")
    course = scan_course(cfg.classes_dir / "DSC80", cfg, today=TODAY)
    assert course.quarter == Quarter(2026, Term.SP)
    cfg.summer_sessions = True
    course = scan_course(cfg.classes_dir / "DSC80", cfg, today=TODAY)
    assert course.quarter == Quarter(2026, Term.S1)


def test_empty_folder_uses_its_own_date(cfg: Config) -> None:
    (cfg.classes_dir / "DSC148").mkdir()
    course = scan_course(cfg.classes_dir / "DSC148", cfg, today=TODAY)
    assert course.source == "folder"
    assert course.last_activity is None


def test_scan_all(desktop: Config) -> None:
    courses, others = scan(desktop, today=TODAY, check_git=False)
    assert {c.name: c.quarter.code for c in courses} == {
        "DSC140a": "FA26",
        "DSC190": "FA26",
        "DSC20": "WI26",
        "DSC40B": "SP26",
    }
    assert [p.name for p in others] == ["VSCode.app"]


def test_repo_with_no_remote_and_uncommitted_work(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.py").write_text("print(1)\n")
    status = repo_status(repo)
    assert status.changed == 1
    assert not status.has_remote
    assert status.problems == ["1 uncommitted file", "no remote"]


def test_repo_ahead_of_upstream(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    repo = tmp_path / "repo"
    git(tmp_path, "clone", "-q", str(remote), str(repo))
    (repo / "a.py").write_text("1\n")
    git(repo, "add", "a.py")
    git(repo, "commit", "-q", "-m", "one")
    git(repo, "push", "-q", "-u", "origin", "HEAD:main")
    assert repo_status(repo).problems == []

    for n in range(2):
        (repo / "a.py").write_text(f"{n}\n")
        git(repo, "commit", "-q", "-am", f"change {n}")
    status = repo_status(repo)
    assert status.unpushed == 2
    assert status.problems == ["2 unpushed commits"]


def test_scan_finds_nested_repos(desktop: Config) -> None:
    repo = desktop.classes_dir / "DSC190" / "assignment_6"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    course = scan_course(desktop.classes_dir / "DSC190", desktop, today=TODAY)
    assert [r.path.name for r in course.repos] == ["assignment_6"]
    assert len(course.repo_problems) == 1


def test_normalize() -> None:
    assert normalize("DSC 40B") == normalize("dsc40b") == normalize("Dsc_40b")
    assert normalize("COGS 108") != normalize("COGS 109")


def test_tree_size(tmp_path: Path) -> None:
    touch(tmp_path / "a" / "b.txt", "2026-01-01", "12345")
    touch(tmp_path / "a" / "c" / "d.txt", "2026-01-01", "123")
    assert tree_size(tmp_path / "a") == 8


def test_weeks_idle_counts_from_last_change(desktop: Config) -> None:
    course = scan_course(desktop.classes_dir / "DSC140a", desktop, today=TODAY)
    assert course.weeks_idle(TODAY) == 9  # last change Oct 2


def test_weeks_idle_starts_no_earlier_than_the_quarter() -> None:
    # Made over winter break, then nothing changed in it.
    wi27 = Quarter(2027, Term.WI)
    made = datetime(2026, 12, 10)
    course = Course("DSC148", Path("DSC148"), wi27, "marker", made, size=0)
    assert course.weeks_idle(date(2027, 1, 20)) == 2
    assert course.weeks_idle(date(2027, 2, 15)) == 6
    empty = Course("DSC148", Path("DSC148"), wi27, "folder", None, size=0)
    assert empty.weeks_idle(date(2027, 2, 15)) == 6
    assert empty.weeks_idle(date(2026, 12, 20)) == 0  # quarter hasn't started
