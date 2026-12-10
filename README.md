# new-quarter

Every quarter my Desktop fills up with class folders I'm done with (`DSC20`,
`DSC40B`, `DSC80`, ...) sitting next to the ones I'm using now. `new-quarter`
works out which quarter each class folder is from, files the old ones away
under `~/Documents/School/<quarter>/`, and sets up folders for next quarter's
classes. Before anything moves, it warns about git repos with work that isn't
pushed, and it can undo its last change.

## Usage

Install it with uv, either into a project or as a standalone tool:

```bash
uv add "git+https://github.com/Gabriel04Perez/new_quarter.git"
uv tool install "git+https://github.com/Gabriel04Perez/new_quarter.git"
```

Then, at the end of a quarter:

```bash
new-quarter init                  # write ~/.config/new-quarter/config.toml
new-quarter                       # every class folder, its quarter, unsaved git work
new-quarter archive --dry-run     # preview moving past-quarter classes into the archive
new-quarter archive --clean       # do it, deleting .venv/node_modules first (asks first)
new-quarter rollover WI27 DSC148 DSC180A COGS108
                                  # start Winter 2027: archive every class not listed,
                                  # make folders for the new ones
new-quarter undo                  # changed your mind? put the last change back
```

And any time:

```bash
new-quarter create WI27 DSC148    # just make a new course folder
new-quarter tree                  # the archive, quarter by quarter
cd "$(new-quarter where dsc40b)"  # jump to a class folder, archived or not
```

Run `new-quarter help` to list every command, and `new-quarter help archive`
(or `new-quarter archive --help`) for one command's options. Commands that
move things take `--dry-run` / `-n` to show the plan without changing
anything, and `--yes` / `-y` to skip the confirmation prompt.

### What each command does

| Command | What it does |
|---|---|
| `new-quarter` / `status` | Lists each course folder with its quarter, how that was decided, last change, size, rebuildable space, and git repos with uncommitted or unpushed work. `-v` lists the git details for every course, not just old ones. |
| `archive [COURSE...]` | Moves courses to `<archive>/<quarter>/<course>`. With no names, it shows the plan for every course from a past quarter and asks to go ahead. Then it asks about each course from this quarter that hasn't changed in 5 weeks (a class you dropped, say). `--yes` and `--dry-run` only list those. `--all` moves every course, `--quarter SP26` overrides the guessed quarter, and `--clean` deletes rebuildable folders first. It never overwrites: a second `DSC20` becomes `DSC20 (2)`. |
| `create QUARTER COURSE...` | Makes course folders from your template (by default `HW/ Labs/ Lectures/ Notes/ Projects/` plus a `COURSE.md` for links and grading weights). Skips courses that already exist. |
| `rollover QUARTER COURSE...` | Archives every course not listed and creates the listed ones that don't exist yet. Listed courses that already exist (a two-quarter sequence) stay put, and so do courses passed with `--keep` (an incomplete). |
| `undo` | Reverses the last `archive`, `create`, or `rollover`, one command at a time. If that archive also moved idle courses you said yes to, it asks about the past-quarter courses and the idle ones separately. New folders are removed only if nothing in them changed, and nothing is ever moved on top of an existing folder. Folders deleted by `--clean` can't come back (rebuild them with `uv sync`). |
| `where COURSE` | Prints the path to a course folder: the current one first, then archived ones newest first, including classes you filed away by hand. Matching ignores case and spaces (`dsc 40b` finds `DSC40B`). `--all` prints every match. |
| `tree` | Shows the archive grouped by quarter. |
| `help [COMMAND]` | Lists every command, or shows one command's arguments and options. |
| `init` | Writes a commented config file and reports which folders it thinks are courses. |

### How it decides which quarter a folder is from

Quarters use UCSD's codes: `WI`, `SP`, `S1`, `S2`, `FA` plus a two-digit year
(`FA26` is Fall 2026). Commands also accept `fall 2026`, `2026-fa`, `Winter27`,
and similar. For each course folder, `new-quarter` uses the first of these that
works:

1. **marker**: a `.new-quarter.toml` file, written by `create` and `archive`.
2. **name**: a term code inside a file or folder name near the top, like
   `DSC40B_SP26_STARTERCODE` or `dsc80-2026-sp`. It skips look-alikes such as
   `Spotify` or `ps1`.
3. **activity**: the date of the most recently changed file, ignoring
   `.DS_Store`, `.git`, and rebuildable folders. Finals week and the break
   after it count toward the quarter that just ended. Summer counts toward
   Spring unless you set `summer_sessions = true`.

The current quarter comes from today's date, or from the newest quarter you
have already created folders for. So after a `rollover` during winter break,
the new quarter counts as current.

### Configuration

`new-quarter init` writes `~/.config/new-quarter/config.toml`. Use
`--config PATH` or the `NEW_QUARTER_CONFIG` environment variable to point at a
different file. Every setting is optional:

```toml
classes_dir = "~/Desktop"                 # where current classes live
archive_dir = "~/Documents/School"        # where old ones go
archive_name = "{year}-{index} {season}"  # "2026-5 Fall"; also {code} {term} {yy}
course_pattern = '^{subject} ?\d{1,3}[A-Za-z]{0,2}$'  # DSC40B, "COGS 108"
ignore = ["CSE 11"]                       # course names to leave alone
template = ["HW", "Labs", "Lectures", "Notes", "Projects"]
# template_dir = "~/Documents/School/_template"  # or copy a whole folder;
#   {{course}}, {{quarter}}, {{code}} in its .md/.txt files are filled in
clean = [".venv", "venv", "__pycache__", ".ipynb_checkpoints", "node_modules"]
summer_sessions = false
idle_weeks = 5                            # archive asks about current courses idle this long; 0 = never
```

`course_pattern` decides which folders in `classes_dir` are courses.
`{subject}` in it matches any of UCSD's
[subject codes](https://blink.ucsd.edu/instructors/courses/schedule-of-classes/subject-codes.html)
(`DSC`, `MATH`, `LIGN`, `TDGE`, ...) in any case, so `cse100`, `DSC 40B`,
and `LIGN 101` count but `Week 10` and `Lab 2` don't. If your department's
code is newer than new-quarter's list, write `(?:{subject}|ABC)` in its
place. At another school, use `[A-Za-z]{2,5}` to accept any letters.

The undo history is stored in `<archive_dir>/.new-quarter/history.jsonl`.

### Development

```bash
uv sync
uv run pytest                          # 130+ tests, including real git repos
uv run mypy src tests scripts
uv run ruff check && uv run ruff format --check
uv run python scripts/screenshots.py   # regenerate docs/images/*.svg
```

Documentation site: <https://gabriel04perez.github.io/new_quarter/>
