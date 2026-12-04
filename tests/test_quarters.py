from datetime import date

import pytest

from new_quarter.quarters import Quarter, QuarterError, Term, quarter_hints

FA26 = Quarter(2026, Term.FA)
WI27 = Quarter(2027, Term.WI)
SP26 = Quarter(2026, Term.SP)


@pytest.mark.parametrize(
    "text",
    [
        "FA26",
        "fa26",
        "FA2026",
        "Fall 2026",
        "fall26",
        "2026-fa",
        "2026 Fall",
        " fa-26 ",
    ],
)
def test_parse_fall_2026_spellings(text: str) -> None:
    assert Quarter.parse(text) == FA26


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("WI27", WI27),
        ("SP26", SP26),
        ("S127", Quarter(2027, Term.S1)),
        ("su2 2027", Quarter(2027, Term.S2)),
        ("Summer 1 2027", Quarter(2027, Term.S1)),
        ("winter 2027", WI27),
    ],
)
def test_parse_other_terms(text: str, expected: Quarter) -> None:
    assert Quarter.parse(text) == expected


@pytest.mark.parametrize("text", ["", "FA", "26", "autumn 2026", "FA 226", "DSC190"])
def test_parse_rejects_garbage(text: str) -> None:
    with pytest.raises(QuarterError):
        Quarter.parse(text)


def test_code_season_and_str() -> None:
    assert FA26.code == "FA26"
    assert Quarter(2027, Term.S1).code == "S127"
    assert str(FA26) == "Fall 2026"
    assert str(Quarter(2027, Term.S2)) == "Summer 2 2027"


def test_quarters_sort_chronologically() -> None:
    qs = [WI27, FA26, Quarter(2026, Term.S1), SP26, Quarter(2026, Term.WI)]
    assert [q.code for q in sorted(qs)] == ["WI26", "SP26", "S126", "FA26", "WI27"]


def test_folder_name_fields() -> None:
    assert FA26.folder_name("{year}-{index} {season}") == "2026-5 Fall"
    assert WI27.folder_name("{code}") == "WI27"
    assert SP26.folder_name("{term}{yy}") == "SP26"


def test_next_quarter() -> None:
    assert FA26.next() == WI27
    assert SP26.next() == FA26
    assert SP26.next(summer=True) == Quarter(2026, Term.S1)
    assert Quarter(2026, Term.S2).next(summer=True) == FA26


@pytest.mark.parametrize(
    ("day", "code"),
    [
        (date(2026, 1, 5), "WI26"),
        (date(2026, 3, 20), "WI26"),  # finals week
        (date(2026, 3, 28), "WI26"),  # spring break counts as winter
        (date(2026, 3, 30), "SP26"),
        (date(2026, 6, 12), "SP26"),
        (date(2026, 7, 10), "S126"),
        (date(2026, 8, 20), "S226"),
        (date(2026, 9, 24), "FA26"),
        (date(2026, 12, 4), "FA26"),
        (date(2026, 12, 31), "FA26"),
    ],
)
def test_from_date(day: date, code: str) -> None:
    assert Quarter.from_date(day).code == code


def test_from_date_without_summer_counts_summer_as_spring() -> None:
    assert Quarter.from_date(date(2026, 7, 10), summer=False) == SP26
    assert Quarter.from_date(date(2026, 8, 20), summer=False) == SP26


@pytest.mark.parametrize(
    ("name", "codes"),
    [
        ("DSC40B_SP26_STARTERCODE", ["SP26"]),
        ("dsc190-tools-2026-fa", ["FA26"]),
        ("dsc80-2026-sp", ["SP26"]),
        ("Lecture Notes Fall 2025", ["FA25"]),
        ("hw1_wi24.pdf", ["WI24"]),
    ],
)
def test_quarter_hints_found(name: str, codes: list[str]) -> None:
    hints = quarter_hints(name, today=date(2026, 12, 4))
    assert [q.code for q in hints] == codes


@pytest.mark.parametrize(
    "name",
    [
        "Spotify-Data-Project",
        "pset3_problem5.py",
        "ps12.py",
        "sp500_prices.csv",
        "lab_sp_01",  # Spring 2001 is not plausible
        "fa2031",  # too far in the future
        "DailyCheckOct.20.Rmd",
        "dsc40b-hw3",
    ],
)
def test_quarter_hints_ignores_lookalikes(name: str) -> None:
    assert quarter_hints(name, today=date(2026, 12, 4)) == []


@pytest.mark.parametrize(
    ("code", "start"),
    [
        ("WI27", date(2027, 1, 1)),
        ("SP26", date(2026, 3, 29)),
        ("S226", date(2026, 8, 2)),
        ("FA26", date(2026, 9, 20)),
    ],
)
def test_quarter_start(code: str, start: date) -> None:
    assert Quarter.parse(code).start == start
