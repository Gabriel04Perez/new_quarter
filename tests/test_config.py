import sys
from pathlib import Path

import pytest

from new_quarter import config
from new_quarter.config import Config, ConfigError

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10 has no tomllib; tomli is the same module, from PyPI.
    import tomli as tomllib


def test_defaults_when_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEW_QUARTER_CONFIG", str(tmp_path / "missing.toml"))
    cfg = config.load()
    assert cfg.classes_dir == Path("~/Desktop").expanduser()
    assert cfg.path is None


def test_explicit_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="does not exist"):
        config.load(tmp_path / "nope.toml")


def test_load_values(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'classes_dir = "~/classes"\n'
        'archive_dir = "/tmp/archive"\n'
        'archive_name = "{code}"\n'
        'template = ["hw", "notes"]\n'
        "summer_sessions = true\n"
        "idle_weeks = 3\n"
    )
    cfg = config.load(path)
    assert cfg.idle_weeks == 3
    assert cfg.classes_dir == Path.home() / "classes"
    assert cfg.archive_dir == Path("/tmp/archive")
    assert cfg.archive_name == "{code}"
    assert cfg.template == ["hw", "notes"]
    assert cfg.summer_sessions is True
    assert cfg.path == path


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ("colour = 1", "unknown setting"),
        ("classes_dir = 3", "must be a string"),
        ("template = ['hw', 3]", "list of strings"),
        ("summer_sessions = 'yes'", "true or false"),
        ("idle_weeks = -1", "whole number"),
        ("idle_weeks = 2.5", "whole number"),
        ("idle_weeks = true", "whole number"),
        ("course_pattern = '(['", "valid regex"),
        ("archive_name = '{semester}'", "unknown field"),
        ("archive_name = '{year}/{term}'", "single, non-empty"),
        ("template = ['../escape']", "relative path"),
        ("classes_dir = ", "not valid TOML"),
    ],
)
def test_bad_values(tmp_path: Path, toml: str, message: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(toml + "\n")
    with pytest.raises(ConfigError, match=message):
        config.load(path)


def test_render_round_trips() -> None:
    cfg = Config(
        classes_dir=Path.home() / "Desktop",
        archive_dir=Path("/Volumes/Backup/School"),
        ignore=["VSCode.app"],
        template_dir=Path.home() / "template",
        summer_sessions=True,
    )
    data = tomllib.loads(config.render(cfg))
    assert data["classes_dir"] == "~/Desktop"
    assert data["archive_dir"] == "/Volumes/Backup/School"
    assert data["template_dir"] == "~/template"
    loaded = config.from_dict(data)
    assert loaded.classes_dir == cfg.classes_dir
    assert loaded.archive_dir == cfg.archive_dir
    assert loaded.course_pattern == cfg.course_pattern
    assert loaded.ignore == ["VSCode.app"]
    assert loaded.summer_sessions is True


def test_default_config_renders_and_loads() -> None:
    data = tomllib.loads(config.render(Config()))
    assert "template_dir" not in data
    assert config.from_dict(data).template == config.DEFAULT_TEMPLATE


@pytest.mark.parametrize(
    "name", ["DSC190", "DSC40B", "DSC140a", "MATH 183", "COGS 108", "BILD 1"]
)
def test_course_names(name: str) -> None:
    assert Config().is_course_name(name)


@pytest.mark.parametrize(
    "name",
    ["VSCode.app", "Qualcomm Workshop Code Spring 2026", ".hidden1", "Screenshots"],
)
def test_not_course_names(name: str) -> None:
    assert not Config().is_course_name(name)


def test_ignore_list() -> None:
    assert not Config(ignore=["CSE 11"]).is_course_name("CSE 11")
