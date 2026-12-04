import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from new_quarter.config import Config


def touch(path: Path, when: str, content: str = "x") -> Path:
    """Create a file whose modification time is ``when`` (YYYY-MM-DD)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    ts = datetime.fromisoformat(when).timestamp()
    os.utime(path, (ts, ts))
    return path


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    )


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    classes = tmp_path / "Desktop"
    classes.mkdir()
    return Config(classes_dir=classes, archive_dir=tmp_path / "School")


@pytest.fixture
def desktop(cfg: Config) -> Config:
    """A Desktop like the author's: two old courses, two current, some clutter."""
    d = cfg.classes_dir
    touch(d / "DSC20" / "HW" / "hw1.py", "2026-02-10")
    touch(d / "DSC20" / "Labs" / "lab3.ipynb", "2026-03-15")
    touch(d / "DSC40B" / "DSC40B_SP26_STARTERCODE" / "hw.py", "2026-12-01")
    touch(d / "DSC140a" / "HW1.py", "2026-10-02")
    touch(d / "DSC140a" / ".venv" / "lib" / "big.so", "2026-10-02", "y" * 5000)
    touch(d / "DSC190" / "answers.txt", "2026-12-03")
    touch(d / "VSCode.app" / "Contents" / "Info.plist", "2026-12-01")
    touch(d / "notes.txt", "2026-12-01")
    return cfg
