"""End-to-end tests that run the real commands against a fake Desktop."""

import os
import re
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from new_quarter import config
from new_quarter.cli import app
from new_quarter.config import Config

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10 has no tomllib; tomli is the same module, from PyPI.
    import tomli as tomllib

runner = CliRunner()


@pytest.fixture
def env(desktop: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    """Point the CLI at the fake Desktop through a real config file."""
    path = tmp_path / "config.toml"
    path.write_text(config.render(desktop))
    monkeypatch.setenv("NEW_QUARTER_CONFIG", str(path))
    monkeypatch.setenv("NEW_QUARTER_TODAY", "2026-12-04")
    monkeypatch.setenv("COLUMNS", "120")
    return desktop


# Typer colors its help when GITHUB_ACTIONS is set, which splits words like
# --dry-run with escape codes. Tests check the plain text.
ANSI_CODES = re.compile(r"\x1b\[[0-9;]*m")


def run(*args: str, input: str | None = None) -> tuple[int, str]:
    result = runner.invoke(app, list(args), input=input)
    return result.exit_code, ANSI_CODES.sub("", result.output)


def test_help_lists_commands() -> None:
    code, out = run("--help")
    assert code == 0
    for command in (
        "status",
        "archive",
        "create",
        "rollover",
        "undo",
        "where",
        "tree",
        "init",
    ):
        assert command in out


def test_help_command_is_the_same_list_as_help_option() -> None:
    code, out = run("help")
    assert code == 0
    assert "rollover" in out and "Start a new quarter" in out
    assert out == run("--help")[1]


def test_help_for_one_command() -> None:
    code, out = run("help", "archive")
    assert code == 0
    assert "--dry-run" in out and "--clean" in out
    assert "Start a new quarter" not in out


def test_help_for_unknown_command() -> None:
    code, out = run("help", "archvie")
    assert code == 1
    assert "there's no 'archvie' command" in out


def test_bare_command_shows_status(env: Config) -> None:
    code, out = run()
    assert code == 0
    assert "current quarter: Fall 2026 (FA26)" in out
    assert "DSC40B" in out and "SP26" in out
    assert "2 courses from past quarters" in out
    assert "VSCode.app" in out  # listed as skipped


def test_archive_dry_run_changes_nothing(env: Config) -> None:
    code, out = run("archive", "--dry-run")
    assert code == 0
    assert "2026-1 Winter/DSC20" in out
    assert "2026-2 Spring/DSC40B" in out
    assert "Dry run" in out
    assert (env.classes_dir / "DSC20").exists()


def test_archive_asks_first(env: Config) -> None:
    code, out = run("archive", input="n\n")
    assert code == 1
    assert "Cancelled" in out
    assert "Archive it?" not in out  # saying no stops before the idle questions
    assert (env.classes_dir / "DSC20").exists()

    # The second answer is for DSC140a, which hasn't changed in 9 weeks.
    code, out = run("archive", input="y\nn\n")
    assert code == 0
    assert "archived 2" in out
    assert not (env.classes_dir / "DSC20").exists()
    assert (env.classes_dir / "DSC140a").exists()


def test_status_points_out_idle_courses(env: Config) -> None:
    code, out = run()
    assert code == 0
    assert "no changes in 9 weeks" in out
    assert "No changes in 5+ weeks: DSC140a." in out


def test_archive_asks_about_idle_courses_after_go_ahead(env: Config) -> None:
    code, out = run("archive", input="y\ny\n")
    assert code == 0, out
    question = "DSC140a is from FA26, but nothing in it has changed in 9 weeks."
    assert out.index("Go ahead?") < out.index(question)
    assert "archived 3" in out
    assert (env.archive_dir / "2026-5 Fall" / "DSC140a" / "HW1.py").exists()
    assert (env.classes_dir / "DSC190").exists()  # changed yesterday, not asked


def test_archive_asks_about_idle_courses_right_away(env: Config) -> None:
    run("archive", "DSC20", "DSC40B", "-y")
    code, out = run("archive", input="y\n")
    assert code == 0, out
    assert "Every course folder is from this quarter" in out
    assert "Go ahead?" not in out
    assert "DSC140a is from FA26" in out
    assert "archived 1" in out
    assert not (env.classes_dir / "DSC140a").exists()


def test_idle_question_mentions_what_clean_deletes(env: Config) -> None:
    code, out = run("archive", "--clean", input="y\ny\n")
    assert code == 0, out
    assert "9 weeks (--clean deletes 5.0 KB). Archive it?" in out
    assert not (env.archive_dir / "2026-5 Fall" / "DSC140a" / ".venv").exists()


def test_dry_run_and_yes_never_archive_idle_courses(env: Config) -> None:
    code, out = run("archive", "--dry-run")
    assert code == 0
    assert out.index("2026-2 Spring/DSC40B") < out.index(
        "will ask about: DSC140a (9 weeks)"
    )

    code, out = run("archive", "-y")
    assert code == 0
    assert "Left in place, though unchanged for a while: DSC140a" in out
    assert "archived 2" in out
    assert (env.classes_dir / "DSC140a").exists()


def test_idle_weeks_zero_turns_the_question_off(env: Config) -> None:
    env.idle_weeks = 0
    Path(os.environ["NEW_QUARTER_CONFIG"]).write_text(config.render(env))
    code, out = run("archive", input="y\n")
    assert code == 0, out
    assert "archived 2" in out
    assert (env.classes_dir / "DSC140a").exists()


def test_undo_asks_about_past_and_idle_courses_separately(env: Config) -> None:
    run("archive", input="y\ny\n")
    code, out = run("undo", input="y\nn\n")
    assert code == 0, out
    assert "in two parts" in out
    assert out.index("1. Courses from past quarters") < out.index("move DSC20 back")
    assert out.index("2. Courses you chose to archive") < out.index("move DSC140a")
    assert "offer it again" in out
    assert (env.classes_dir / "DSC20").exists()
    assert (env.classes_dir / "DSC40B").exists()
    assert not (env.classes_dir / "DSC140a").exists()

    # The part left behind is what the next undo offers, labeled as such.
    code, out = run("undo", input="y\n")
    assert code == 0, out
    assert "(courses you chose to archive because nothing" in out
    assert "move DSC20" not in out
    assert (env.classes_dir / "DSC140a").exists()

    _, out = run("undo")
    assert "Nothing to undo" in out


def test_undo_idle_part_only(env: Config) -> None:
    run("archive", input="y\ny\n")
    code, out = run("undo", input="n\ny\n")
    assert code == 0, out
    assert (env.classes_dir / "DSC140a").exists()
    assert not (env.classes_dir / "DSC20").exists()

    _, out = run("undo", "--dry-run")
    assert "move DSC20 back" in out and "move DSC140a" not in out
    assert "courses you chose to archive" not in out


def test_undo_both_parts_at_once_or_neither(env: Config) -> None:
    run("archive", input="y\ny\n")
    code, out = run("undo", input="n\nn\n")
    assert code == 1
    assert "Cancelled" in out
    assert not (env.classes_dir / "DSC140a").exists()

    code, out = run("undo", "-y")
    assert code == 0, out
    for name in ("DSC20", "DSC40B", "DSC140a"):
        assert (env.classes_dir / name).exists()
    _, out = run("undo")
    assert "Nothing to undo" in out


def test_archive_named_course_with_quarter_override(env: Config) -> None:
    code, out = run("archive", "dsc190", "--quarter", "fall 2026", "-y")
    assert code == 0, out
    assert (env.archive_dir / "2026-5 Fall" / "DSC190" / "answers.txt").exists()


def test_archive_unknown_course(env: Config) -> None:
    code, out = run("archive", "DSC999", "-y")
    assert code == 1
    assert "no course folder named DSC999" in out


def test_archive_nothing_old(env: Config) -> None:
    run("archive", "-y")
    code, out = run("archive", "-y")
    assert code == 0
    assert "from this quarter" in out


def test_bad_quarter(env: Config) -> None:
    code, out = run("create", "autumn", "DSC148")
    assert code == 1
    assert "can't read 'autumn' as a quarter" in out


def test_create_then_status_and_undo(env: Config) -> None:
    code, out = run("create", "WI27", "DSC148", "DSC190")
    assert code == 0, out
    assert "create" in out and "keep" in out
    assert (env.classes_dir / "DSC148" / "COURSE.md").exists()

    _, out = run("status")
    # Starting Winter early makes it the current quarter.
    assert "current quarter: Winter 2027" in out

    code, out = run("undo", "-y")
    assert code == 0
    assert not (env.classes_dir / "DSC148").exists()


def test_rollover_end_to_end(env: Config) -> None:
    code, out = run("rollover", "WI27", "DSC148", "DSC180A", "--keep", "DSC190", "-y")
    assert code == 0, out
    left = sorted(p.name for p in env.classes_dir.iterdir())
    assert left == ["DSC148", "DSC180A", "DSC190", "VSCode.app", "notes.txt"]

    code, out = run("tree")
    assert "2026-1 Winter" in out and "DSC20" in out
    assert "2026-5 Fall" in out and "DSC140a" in out

    code, out = run("where", "dsc 40b")
    assert out.strip() == str(env.archive_dir / "2026-2 Spring" / "DSC40B")

    code, out = run("undo", "-y")
    assert code == 0
    assert (env.classes_dir / "DSC20").exists()
    assert not (env.classes_dir / "DSC148").exists()


def test_rollover_to_past_quarter_is_refused(env: Config) -> None:
    code, out = run("rollover", "SP26", "DSC148", "-y")
    assert code == 1
    assert "before the current quarter" in out


def test_undo_with_nothing_to_undo(env: Config) -> None:
    code, out = run("undo")
    assert code == 0
    assert "Nothing to undo" in out


def test_where_prefers_current_folder(env: Config) -> None:
    run("archive", "DSC190", "-y")
    (env.classes_dir / "DSC190").mkdir()
    code, out = run("where", "DSC190", "--all")
    assert code == 0
    assert out.splitlines() == [
        str(env.classes_dir / "DSC190"),
        str(env.archive_dir / "2026-5 Fall" / "DSC190"),
    ]


def test_where_partial_match_and_miss(env: Config) -> None:
    code, out = run("where", "dsc4")
    assert out.strip().endswith("DSC40B")
    code, out = run("where", "cse11")
    assert code == 1


def test_init_writes_a_loadable_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "cfg" / "config.toml"
    classes = tmp_path / "classes"
    (classes / "DSC148").mkdir(parents=True)
    code, out = run(
        "--config",
        str(path),
        "init",
        "--classes-dir",
        str(classes),
        "--archive-dir",
        str(tmp_path / "old"),
    )
    assert code == 0, out
    assert "DSC148" in out
    data = tomllib.loads(path.read_text())
    assert Path(data["classes_dir"]).expanduser() == classes
    code, out = run("--config", str(path), "init")
    assert code == 1
    assert "already exists" in out


def test_broken_config_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "config.toml"
    path.write_text("classes_dir = 3\n")
    monkeypatch.setenv("NEW_QUARTER_CONFIG", str(path))
    code, out = run("status")
    assert code == 1
    assert "classes_dir must be a string" in out
