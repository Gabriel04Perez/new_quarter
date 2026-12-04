"""End-to-end tests that run the real commands against a fake Desktop."""

import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from new_quarter import config
from new_quarter.cli import app
from new_quarter.config import Config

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


def run(*args: str, input: str | None = None) -> tuple[int, str]:
    result = runner.invoke(app, list(args), input=input)
    return result.exit_code, result.output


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
    assert (env.classes_dir / "DSC20").exists()

    code, out = run("archive", input="y\n")
    assert code == 0
    assert "archived 2" in out
    assert not (env.classes_dir / "DSC20").exists()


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
