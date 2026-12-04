import pytest

from new_quarter import ops
from new_quarter.config import DEFAULT_COURSE_PATTERN, Config
from new_quarter.ops import PlanError
from new_quarter.quarters import Quarter, Term
from new_quarter.subjects import UCSD_SUBJECTS, unknown_subject


def test_codes_are_short_uppercase_words() -> None:
    assert len(UCSD_SUBJECTS) == 217
    for code in UCSD_SUBJECTS:
        assert code.isalpha() and code.isupper() and 2 <= len(code) <= 4, code


def test_every_subject_counts_as_a_course() -> None:
    cfg = Config()
    assert [c for c in UCSD_SUBJECTS if not cfg.is_course_name(f"{c} 1")] == []
    assert [c for c in UCSD_SUBJECTS if not cfg.is_course_name(f"{c}100A")] == []


@pytest.mark.parametrize(
    "name", ["cse100", "Ltwl 19A", "LIGN 101", "PH 1", "SIOB 287", "tdge1"]
)
def test_subject_codes_match_in_any_case(name: str) -> None:
    assert Config().is_course_name(name)


@pytest.mark.parametrize(
    "name", ["Week 10", "Lab 2", "HW 1", "CS 100", "Unit 4", "Ch 3", "OLD1"]
)
def test_lookalikes_without_a_subject_code_are_not_courses(name: str) -> None:
    assert not Config().is_course_name(name)


def test_pattern_without_placeholder_is_a_plain_regex() -> None:
    cfg = Config(course_pattern=r"^[A-Za-z]{2,5} ?\d{1,3}[A-Za-z]{0,2}$")
    assert cfg.is_course_name("Week 10")


def test_extra_code_next_to_placeholder() -> None:
    cfg = Config(course_pattern=r"^(?:{subject}|ABC) ?\d{1,3}$")
    assert cfg.is_course_name("ABC 1")
    assert cfg.is_course_name("dsc 1")
    assert not cfg.is_course_name("XYZ 1")


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("CS100", "CS"),
        ("dcs 40b", "dcs"),
        ("Week 10", "Week"),
        ("DSC40B", None),
        ("Linear Algebra", None),
    ],
)
def test_unknown_subject(name: str, code: str | None) -> None:
    assert unknown_subject(DEFAULT_COURSE_PATTERN, name) == code


def test_unknown_subject_needs_the_placeholder() -> None:
    assert unknown_subject(r"^[A-Z]+\d+$", "CS100") is None


def test_create_names_the_unknown_code(cfg: Config) -> None:
    with pytest.raises(PlanError, match="CS isn't a UCSD subject code"):
        ops.plan_create(cfg, Quarter(2027, Term.WI), ["CS100"], [])


def test_create_explains_other_bad_names(cfg: Config) -> None:
    with pytest.raises(PlanError, match="doesn't look like a course name"):
        ops.plan_create(cfg, Quarter(2027, Term.WI), ["Linear Algebra"], [])
