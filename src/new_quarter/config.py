"""Loading and writing the new-quarter config file.

The config lives at ``~/.config/new-quarter/config.toml`` (override with the
``NEW_QUARTER_CONFIG`` environment variable or ``--config``). Every setting has
a default, so the tool works before you ever run ``new-quarter init``.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import subjects

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10 has no tomllib; tomli is the same module, from PyPI.
    import tomli as tomllib

DEFAULT_CONFIG_PATH = Path("~/.config/new-quarter/config.toml")

DEFAULT_TEMPLATE = ["HW", "Labs", "Lectures", "Notes", "Projects"]

# Folders that can always be rebuilt (virtual environments, caches). They break
# when moved anyway, since venvs hard-code their own absolute path.
DEFAULT_CLEAN = [
    ".venv",
    "venv",
    "__pycache__",
    ".ipynb_checkpoints",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".Rproj.user",
]

# Matches course folders like DSC190, DSC40B, DSC140a, "MATH 183", "COGS 108".
# {subject} is any UCSD subject code, so "Week 10" and "Lab 2" don't match.
DEFAULT_COURSE_PATTERN = r"^{subject} ?\d{1,3}[A-Za-z]{0,2}$"


class ConfigError(ValueError):
    """Raised for a missing or malformed setting."""


@dataclass
class Config:
    """All settings, with paths already expanded."""

    classes_dir: Path = field(default_factory=lambda: Path("~/Desktop").expanduser())
    archive_dir: Path = field(
        default_factory=lambda: Path("~/Documents/School").expanduser()
    )
    archive_name: str = "{year}-{index} {season}"
    course_pattern: str = DEFAULT_COURSE_PATTERN
    ignore: list[str] = field(default_factory=list)
    template: list[str] = field(default_factory=lambda: list(DEFAULT_TEMPLATE))
    template_dir: Path | None = None
    clean: list[str] = field(default_factory=lambda: list(DEFAULT_CLEAN))
    summer_sessions: bool = False
    idle_weeks: int = 5
    path: Path | None = None  # the file this was loaded from, if any

    @property
    def history_file(self) -> Path:
        """Where the undo log is kept (next to the archive it describes)."""
        return self.archive_dir / ".new-quarter" / "history.jsonl"

    def is_course_name(self, name: str) -> bool:
        if name.startswith(".") or name in self.ignore:
            return False
        return re.match(subjects.expand(self.course_pattern), name) is not None


def config_path(explicit: Path | None = None) -> Path:
    """The config file to use: ``--config``, then the env var, then the default."""
    if explicit is not None:
        return explicit.expanduser()
    if env := os.environ.get("NEW_QUARTER_CONFIG"):
        return Path(env).expanduser()
    return DEFAULT_CONFIG_PATH.expanduser()


def load(explicit: Path | None = None) -> Config:
    """Load the config, falling back to defaults when there is no file."""
    path = config_path(explicit)
    if not path.exists():
        if explicit is not None:
            raise ConfigError(f"config file {path} does not exist")
        return Config()
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from e
    cfg = from_dict(data)
    cfg.path = path
    return cfg


def from_dict(data: dict[str, Any]) -> Config:
    """Build a Config from parsed TOML, checking every value's type."""
    cfg = Config()
    known = {
        "classes_dir",
        "archive_dir",
        "archive_name",
        "course_pattern",
        "ignore",
        "template",
        "template_dir",
        "clean",
        "summer_sessions",
        "idle_weeks",
    }
    if unknown := sorted(set(data) - known):
        raise ConfigError(f"unknown setting(s): {', '.join(unknown)}")

    if "classes_dir" in data:
        cfg.classes_dir = _path(data, "classes_dir")
    if "archive_dir" in data:
        cfg.archive_dir = _path(data, "archive_dir")
    if "template_dir" in data:
        cfg.template_dir = _path(data, "template_dir")
    if "archive_name" in data:
        cfg.archive_name = _str(data, "archive_name")
    if "course_pattern" in data:
        cfg.course_pattern = _str(data, "course_pattern")
    for key in ("ignore", "template", "clean"):
        if key in data:
            setattr(cfg, key, _str_list(data, key))
    if "summer_sessions" in data:
        if not isinstance(data["summer_sessions"], bool):
            raise ConfigError("summer_sessions must be true or false")
        cfg.summer_sessions = data["summer_sessions"]
    if "idle_weeks" in data:
        value = data["idle_weeks"]
        # bool is a subclass of int, so `idle_weeks = true` would sneak through.
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ConfigError("idle_weeks must be a whole number, 0 or more")
        cfg.idle_weeks = value

    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    try:
        re.compile(subjects.expand(cfg.course_pattern))
    except re.error as e:
        raise ConfigError(f"course_pattern is not a valid regex: {e}") from e
    try:
        name = cfg.archive_name.format(
            year=2026, yy="26", code="FA26", term="FA", season="Fall", index=5
        )
    except (KeyError, IndexError, ValueError) as e:
        raise ConfigError(
            f"archive_name {cfg.archive_name!r} uses an unknown field {e}; "
            "use {year}, {yy}, {code}, {term}, {season}, or {index}"
        ) from e
    if "/" in name or not name.strip():
        raise ConfigError("archive_name must produce a single, non-empty folder name")
    for entry in cfg.template:
        if Path(entry).is_absolute() or ".." in Path(entry).parts:
            raise ConfigError(f"template entry {entry!r} must be a relative path")


def _path(data: dict[str, Any], key: str) -> Path:
    return Path(_str(data, key)).expanduser()


def _str(data: dict[str, Any], key: str) -> str:
    value = data[key]
    if not isinstance(value, str):
        raise ConfigError(f"{key} must be a string")
    return value


def _str_list(data: dict[str, Any], key: str) -> list[str]:
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{key} must be a list of strings")
    return list(value)


def _home_relative(path: Path) -> str:
    """Show a path with ``~`` instead of the home directory."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _toml_str(value: str) -> str:
    # JSON string escapes are valid TOML basic-string escapes.
    return json.dumps(value)


def _toml_raw(value: str) -> str:
    """A TOML literal string (no escapes), so regexes stay readable."""
    if "'" in value or "\n" in value:
        return _toml_str(value)
    return f"'{value}'"


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(_toml_str(v) for v in values) + "]"


def render(cfg: Config) -> str:
    """Write a Config back out as a commented TOML file."""
    template_dir = (
        f"template_dir = {_toml_str(_home_relative(cfg.template_dir))}"
        if cfg.template_dir
        else '# template_dir = "~/Documents/School/_template"'
    )
    return f"""\
# new-quarter configuration. Run `new-quarter --help` for what each command does.

# The folder your current classes live in, one folder per course.
classes_dir = {_toml_str(_home_relative(cfg.classes_dir))}

# Where old classes go. Each course lands in <archive_dir>/<quarter>/<course>.
archive_dir = {_toml_str(_home_relative(cfg.archive_dir))}

# How quarter folders are named. Fields: {{year}} {{yy}} {{code}} {{term}}
# {{season}} {{index}}. The default, "{{year}}-{{index}} {{season}}", gives
# "2026-5 Fall" and sorts chronologically.
archive_name = {_toml_str(cfg.archive_name)}

# A folder in classes_dir counts as a course if its name matches this regex.
# {{subject}} stands for any UCSD subject code (DSC, MATH, COGS, ...) in any
# case. For a code that isn't on new-quarter's list yet, write
# (?:{{subject}}|ABC) instead; to allow any letters, use [A-Za-z]{{2,5}}.
course_pattern = {_toml_raw(cfg.course_pattern)}

# Folder names in classes_dir that are never courses, even if they match.
ignore = {_toml_list(cfg.ignore)}

# Folders created inside every new course folder.
template = {_toml_list(cfg.template)}

# Or copy a whole folder for each new course instead. {{{{course}}}},
# {{{{quarter}}}} and {{{{code}}}} in .md/.txt files are filled in.
{template_dir}

# Rebuildable folders that `--clean` deletes before archiving.
clean = {_toml_list(cfg.clean)}

# Set to true if you take summer classes. When false, files touched over the
# summer count toward Spring.
summer_sessions = {"true" if cfg.summer_sessions else "false"}

# `archive` also asks about courses from this quarter that nothing has changed
# in for this many weeks, like a class you dropped. 0 turns that off.
idle_weeks = {cfg.idle_weeks}
"""
