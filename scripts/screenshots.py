"""Regenerate the terminal screenshots in docs/images/.

Builds a throwaway home folder whose Desktop looks like mine at the end of
Fall 2026, runs real new-quarter commands against it, and saves each
command's output as an SVG. Run it with:

    uv run python scripts/screenshots.py
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from rich.console import Console

from new_quarter import cli

IMAGES = Path(__file__).resolve().parent.parent / "docs" / "images"
WIDTH = 108


def touch(path: Path, when: str, *, size: int = 0, text: str = "x\n") -> None:
    """Make a file with a given modification time (and, cheaply, a size)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if size:
        with path.open("wb") as f:
            f.truncate(size)  # sparse, so it takes no real space
    else:
        path.write_text(text)
    ts = datetime.fromisoformat(when).timestamp()
    os.utime(path, (ts, ts))


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def build(home: Path) -> None:
    d = home / "Desktop"

    # Winter 2026
    touch(d / "DSC20/HW/hw7.py", "2026-03-10 22:14", size=6_200)
    touch(d / "DSC20/Project/maze_solver.py", "2026-03-12 23:50", size=14_800)
    touch(d / "DSC20/Labs/lab9.py", "2026-03-15 18:02", size=3_100)

    # Spring 2026
    touch(d / "DSC40B/DSC40B_SP26_STARTERCODE/hw1.py", "2026-04-02 10:00")
    hw = d / "DSC40B/dsc40b-hw7"
    touch(hw / "solution.py", "2026-05-29 23:40")
    git(hw, "init", "-q", "-b", "main")
    commit(hw, "hw7")
    touch(hw / "solution.py", "2026-06-02 01:12", text="# one more fix\n")

    touch(d / "DSC80/Labs/lab08.ipynb", "2026-05-20 21:00", size=2_400_000)
    remote = home / "remotes/dsc80-2026-sp.git"
    remote.parent.mkdir(parents=True)
    git(remote.parent, "init", "-q", "--bare", "-b", "main", str(remote))
    proj = d / "DSC80/dsc80-2026-sp"
    git(d / "DSC80", "clone", "-q", str(remote), str(proj))
    touch(proj / "projects/project04/project.py", "2026-06-01 20:00")
    commit(proj, "start project 4")
    git(proj, "push", "-q", "-u", "origin", "main")
    for n in range(3):
        touch(
            proj / "projects/project04/project.py",
            f"2026-06-0{3 + n} 16:00",
            text=f"v{n}\n",
        )
        commit(proj, f"project 4 progress {n}")
    touch(
        d / "DSC80/.venv/lib/python3.12/site-packages/pandas/_libs.so",
        "2026-04-01 09:00",
        size=181_000_000,
    )

    # Fall 2026
    touch(d / "DSC100/flights-small.csv", "2026-10-01 12:00", size=41_000_000)
    touch(d / "DSC100/HW Submissions/hw3.sql", "2026-11-20 21:30")
    touch(d / "DSC102/PA1.py", "2026-10-30 23:58", size=9_400)
    touch(d / "DSC102/clicodelog/run.log", "2026-10-30 23:59", size=1_300_000)
    touch(d / "DSC106/project3/index.html", "2026-12-01 14:00")
    touch(
        d / "DSC106/project3/node_modules/d3/dist/d3.js",
        "2026-11-10 10:00",
        size=118_000_000,
    )
    touch(d / "DSC140a/HW4.py", "2026-12-03 19:30")
    touch(
        d / "DSC140a/.venv/lib/python3.14/site-packages/torch/libtorch.so",
        "2026-10-02 09:00",
        size=212_000_000,
    )
    touch(d / "DSC152/DailyCheck12.Rmd", "2026-11-24 09:15", size=3_800)
    touch(d / "DSC152/DailyCheck12.pdf", "2026-11-24 09:20", size=240_000)
    touch(d / "DSC190/dsc190-tools-2026-fa/README.md", "2026-12-03 16:20", size=1_800)
    touch(
        d / "DSC190/dsc190-tools-2026-fa/lectures/18/slides.md",
        "2026-11-24 18:28",
        size=8_800,
    )

    # Things on the Desktop that aren't classes
    touch(d / "VSCode.app/Contents/Info.plist", "2026-12-01 10:00")
    touch(d / "Screenshots/screen1.png", "2026-12-02 10:00")

    # Classes filed away by hand, before new-quarter existed
    touch(home / "Documents/School/MATH 183/final_review.pdf", "2025-12-10 10:00")
    touch(home / "Documents/School/Linear Algebra/notes.pdf", "2024-12-11 10:00")

    config = home / ".config/new-quarter/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        'classes_dir = "~/Desktop"\narchive_dir = "~/Documents/School"\n'
        'ignore = ["Screenshots"]\n'
    )


def shoot(name: str, args: list[str], today: str) -> None:
    """Run one command and save its output as docs/images/<name>.svg."""
    rec = Console(
        record=True,
        width=WIDTH,
        force_terminal=False,
        color_system="truecolor",
        highlight=False,
        file=io.StringIO(),
    )
    rec.print(f"[bold green]$[/] new-quarter {' '.join(args)}".rstrip())
    cli.console = rec
    cli.err = rec
    os.environ["NEW_QUARTER_TODAY"] = today
    with contextlib.suppress(SystemExit):
        cli.app(args, standalone_mode=False)
    IMAGES.mkdir(parents=True, exist_ok=True)
    rec.save_svg(str(IMAGES / f"{name}.svg"), title="new-quarter")
    print(f"wrote docs/images/{name}.svg")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        os.environ.update(
            HOME=str(home),
            GIT_AUTHOR_NAME="Demo",
            GIT_AUTHOR_EMAIL="demo@example.com",
            GIT_COMMITTER_NAME="Demo",
            GIT_COMMITTER_EMAIL="demo@example.com",
        )
        os.environ.pop("NEW_QUARTER_CONFIG", None)
        build(home)
        shoot("status", [], "2026-12-04")
        shoot("archive", ["archive", "--clean", "--yes"], "2026-12-04")
        shoot(
            "rollover",
            [
                "rollover",
                "WI27",
                "DSC148",
                "DSC180A",
                "COGS108",
                "--keep",
                "DSC190",
                "--yes",
            ],
            "2026-12-14",
        )
        shoot("tree", ["tree"], "2026-12-14")
        shoot("undo", ["undo", "--yes"], "2026-12-14")


if __name__ == "__main__":
    main()
