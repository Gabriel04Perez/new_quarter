"""Academic quarters: parsing, ordering, and guessing them from dates and names.

Quarters follow UC San Diego's calendar: Winter, Spring, two Summer Sessions,
and Fall. Short codes look like the ones UCSD uses everywhere: ``FA26``,
``WI27``, ``SP27``, ``S127``, ``S227``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import IntEnum


class Term(IntEnum):
    """A term within an academic year, in calendar order."""

    WI = 1
    SP = 2
    S1 = 3
    S2 = 4
    FA = 5


SEASONS = {
    Term.WI: "Winter",
    Term.SP: "Spring",
    Term.S1: "Summer 1",
    Term.S2: "Summer 2",
    Term.FA: "Fall",
}

# Every spelling of a term that we accept, mapped to the term.
_TERM_WORDS = {
    "fa": Term.FA,
    "fall": Term.FA,
    "wi": Term.WI,
    "winter": Term.WI,
    "sp": Term.SP,
    "spring": Term.SP,
    "s1": Term.S1,
    "su1": Term.S1,
    "summer1": Term.S1,
    "s2": Term.S2,
    "su2": Term.S2,
    "summer2": Term.S2,
}
# Longest first, so "summer1" is tried before "s1" and "spring" before "sp".
_TERM_ALT = "|".join(sorted(_TERM_WORDS, key=len, reverse=True))

_TERM_THEN_YEAR = re.compile(rf"^({_TERM_ALT})(\d{{2}}|\d{{4}})$")
_YEAR_THEN_TERM = re.compile(rf"^(\d{{2}}|\d{{4}})({_TERM_ALT})$")

# Term codes embedded in file and folder names, like "DSC40B_SP26_STARTERCODE"
# or "dsc190-tools-2026-fa". The look-arounds keep us from matching inside
# words ("Spotify", "ps1") or longer numbers ("sp500").
_HINT_TERMS = "fall|fa|winter|wi|spring|sp|s1|s2"
_HINT_TERM_THEN_YEAR = re.compile(
    rf"(?<![a-z0-9])({_HINT_TERMS})[-_ ]?((?:20)?\d{{2}})(?![0-9])", re.IGNORECASE
)
_HINT_YEAR_THEN_TERM = re.compile(
    rf"(?<![0-9])(20\d{{2}})[-_ ]?({_HINT_TERMS})(?![a-z])", re.IGNORECASE
)

# The first day of each term's "span". A span runs from the first day of the
# term until the day before the next term starts, so finals week and the break
# that follows count toward the term that just ended.
_SPAN_STARTS = [
    ((1, 1), Term.WI),
    ((3, 29), Term.SP),
    ((6, 28), Term.S1),
    ((8, 2), Term.S2),
    ((9, 20), Term.FA),
]


class QuarterError(ValueError):
    """Raised when a string can't be read as a quarter."""


@dataclass(frozen=True, order=True)
class Quarter:
    """One academic term, e.g. Fall 2026. Quarters sort chronologically."""

    year: int
    term: Term

    @property
    def code(self) -> str:
        """The short code, e.g. ``FA26``."""
        return f"{self.term.name}{self.year % 100:02d}"

    @property
    def season(self) -> str:
        """The season name, e.g. ``Fall`` or ``Summer 1``."""
        return SEASONS[self.term]

    def __str__(self) -> str:
        return f"{self.season} {self.year}"

    @property
    def start(self) -> date:
        """The first day of this quarter's span (see ``_SPAN_STARTS``)."""
        month, day = next(md for md, term in _SPAN_STARTS if term == self.term)
        return date(self.year, month, day)

    def folder_name(self, fmt: str) -> str:
        """Format this quarter as an archive folder name.

        Available fields: ``{year}`` (2026), ``{yy}`` (26), ``{code}`` (FA26),
        ``{term}`` (FA), ``{season}`` (Fall), and ``{index}`` (1-5, the
        term's position in the calendar year, useful for sorting).
        """
        return fmt.format(
            year=self.year,
            yy=f"{self.year % 100:02d}",
            code=self.code,
            term=self.term.name,
            season=self.season,
            index=int(self.term),
        )

    def next(self, *, summer: bool = False) -> Quarter:
        """The quarter after this one, skipping summer unless ``summer``."""
        if self.term == Term.FA:
            return Quarter(self.year + 1, Term.WI)
        nxt = Quarter(self.year, Term(self.term + 1))
        if not summer and nxt.term in (Term.S1, Term.S2):
            return Quarter(self.year, Term.FA)
        return nxt

    @classmethod
    def parse(cls, text: str) -> Quarter:
        """Read a quarter from text like ``FA26``, ``fall 2026``, or ``2026-fa``."""
        squashed = re.sub(r"[\s_\-]", "", text.strip().lower())
        if m := _TERM_THEN_YEAR.match(squashed):
            word, year = m.group(1), m.group(2)
        elif m := _YEAR_THEN_TERM.match(squashed):
            year, word = m.group(1), m.group(2)
        else:
            raise QuarterError(
                f"can't read {text!r} as a quarter; try something like FA26, "
                "WI27, SP27, S127, or 'Fall 2026'"
            )
        return cls(_full_year(int(year)), _TERM_WORDS[word])

    @classmethod
    def from_date(cls, day: date, *, summer: bool = True) -> Quarter:
        """The quarter that ``day`` falls in (or the break right after it).

        With ``summer=False``, summer dates count toward Spring. That's the
        right call for students who don't take summer classes: touching a
        Spring folder in July shouldn't make it look like a summer course.
        """
        term = Term.WI
        for (month, dom), start_term in _SPAN_STARTS:
            if (day.month, day.day) >= (month, dom):
                term = start_term
        if not summer and term in (Term.S1, Term.S2):
            term = Term.SP
        return cls(day.year, term)


def _full_year(year: int) -> int:
    return 2000 + year if year < 100 else year


def quarter_hints(name: str, *, today: date | None = None) -> list[Quarter]:
    """Find quarter codes embedded in a file or folder name.

    >>> [q.code for q in quarter_hints("DSC40B_SP26_STARTERCODE")]
    ['SP26']
    >>> [q.code for q in quarter_hints("dsc190-tools-2026-fa")]
    ['FA26']
    """
    latest_year = (today or date.today()).year + 1
    found: list[Quarter] = []
    for m in _HINT_TERM_THEN_YEAR.finditer(name):
        term = _TERM_WORDS[m.group(1).lower()]
        found.append(Quarter(_full_year(int(m.group(2))), term))
    for m in _HINT_YEAR_THEN_TERM.finditer(name):
        found.append(Quarter(int(m.group(1)), _TERM_WORDS[m.group(2).lower()]))
    # Years outside a plausible range are almost certainly not term codes
    # (e.g. "lab_sp_01" would otherwise read as Spring 2001).
    return [q for q in found if 2010 <= q.year <= latest_year]
