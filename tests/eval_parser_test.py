import pytest

from blindspot.eval.parser import extract_answer, is_correct, norm_label, parse, same_answer

LABEL = {"answer_type": "label", "answer": "Manual review",
         "choices": ["Start", "Manual review", "Approve loan", "Research and Development", "End"]}
INT = {"answer_type": "int", "answer": "7"}
YN = {"answer_type": "yesno", "answer": "no"}
SET = {"answer_type": "set", "answer": "Blue|Red", "choices": ["Red", "Blue", "Green", "Research and Development"]}


# --- extraction -------------------------------------------------------------
@pytest.mark.parametrize("reply,raw", [
    ("ANSWER: 7", "7"),
    ("blah\nANSWER: 3\nmore thought\nANSWER: 7", "7"),
    ("**ANSWER:** 7", "7"),
    ("> Answer: 7", "7"),
    ("Final answer: 7", "7"),
    ("answer : 7", "7"),
    ("ANSWER：7", "7"),
    ("So the result is ANSWER: Manual review", "Manual review"),
    ("ANSWER: 4\nANSWER:", "4"),             # empty trailing marker ignored
    ("`ANSWER: 5`", "5"),
])
def test_extract(reply, raw):
    assert extract_answer(reply) == raw


@pytest.mark.parametrize("reply", [None, "", "I think it is 7.", "The answer is 7", "ANSWERS 7", "ANSWER:   "])
def test_extract_none(reply):
    assert extract_answer(reply) is None


def test_no_marker_is_unparseable_for_every_type():
    for t in (LABEL, INT, YN, SET):
        assert parse("The answer is 7, Blue, yes, Manual review.", t) is None
        assert not is_correct(None, t)


# --- int -----------------------------------------------------------------------
@pytest.mark.parametrize("raw,val", [
    ("7", "7"), ("+7", "7"), ("07", "7"), ("7.", "7"), ("7 arrows", "7"), ("**7**", "7"),
    ("seven", "7"), ("Seven arrows", "7"), ("7.0", "7"), ("zero", "0"), ("none", "0"), ("(7)", "7"),
])
def test_int_ok(raw, val):
    assert parse(f"reasoning\nANSWER: {raw}", INT) == val


@pytest.mark.parametrize("raw", ["7.5", "3 or 4", "between 6 and 8", "many", "-2", "7 (or seven)", "six or 7"])
def test_int_unparseable(raw):
    assert parse(f"ANSWER: {raw}", INT) is None


def test_int_exact_match():
    assert is_correct(parse("ANSWER: 7", INT), INT)
    assert not is_correct(parse("ANSWER: 8", INT), INT)


# --- label ---------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["Manual review", "manual review", "MANUAL   REVIEW", " manual review. ",
                                 '"Manual review"', "**Manual review**", "'Manual Review'", "`manual review`"])
def test_label_normalised_to_choice(raw):
    assert parse(f"ANSWER: {raw}", LABEL) == "Manual review"
    assert is_correct(parse(f"ANSWER: {raw}", LABEL), LABEL)


def test_label_not_in_choices_is_parsed_but_wrong():
    p = parse("ANSWER: Manual check", LABEL)
    assert p == "manual check"
    assert not is_correct(p, LABEL)


def test_label_partial_does_not_count():
    assert not is_correct(parse("ANSWER: review", LABEL), LABEL)
    assert not is_correct(parse("ANSWER: Manual review step", LABEL), LABEL)


def test_label_without_choices():
    t = {"answer_type": "label", "answer": "Ship order", "choices": None}
    assert is_correct(parse("ANSWER: ship  ORDER", t), t)


def test_label_unicode_quotes_and_dashes():
    t = {"answer_type": "label", "answer": "Re-check", "choices": ["Re-check"]}
    assert parse("ANSWER: “Re–check”", t) == "Re-check"


def test_norm_label():
    assert norm_label("  Foo\t Bar.  ") == "foo bar"


# --- yes/no --------------------------------------------------------------------
@pytest.mark.parametrize("raw,val", [
    ("yes", "yes"), ("Yes.", "yes"), ("YES", "yes"), ("true", "yes"), ("True", "yes"), ("y", "yes"),
    ("no", "no"), ("No, it cannot", "no"), ("false", "no"), ("FALSE", "no"), ("**No**", "no"),
])
def test_yesno(raw, val):
    assert parse(f"ANSWER: {raw}", YN) == val


@pytest.mark.parametrize("raw", ["maybe", "it depends", "unknown", "no idea", "Not sure", "No image provided",
                                 "cannot tell from the text"])
def test_yesno_unparseable(raw):
    assert parse(f"ANSWER: {raw}", YN) is None


def test_yesno_correct():
    assert is_correct("no", YN) and not is_correct("yes", YN)


# --- set -----------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["Blue | Red", "Red|Blue", "red, blue", "Red; Blue", "Red and Blue",
                                 "blue & red", "Red, and Blue", "RED,BLUE", "Blue, Red."])
def test_set_order_insensitive(raw):
    p = parse(f"ANSWER: {raw}", SET)
    assert p == "Blue|Red"
    assert is_correct(p, SET)


def test_set_wrong_members():
    assert not is_correct(parse("ANSWER: Red", SET), SET)
    assert not is_correct(parse("ANSWER: Red, Blue, Green", SET), SET)


def test_set_label_containing_and_is_kept_whole():
    p = parse("ANSWER: Research and Development, Red", SET)
    assert p == "Red|Research and Development"


def test_set_duplicates_collapse():
    assert parse("ANSWER: Red, red, Blue", SET) == "Blue|Red"


def test_set_none():
    assert parse("ANSWER: none", SET) == ""


# --- misc ----------------------------------------------------------------------
def test_answer_alts():
    t = {"answer_type": "label", "answer": "A", "answer_alts": ["B"], "choices": ["A", "B", "C"]}
    assert is_correct("B", t) and not is_correct("C", t)


def test_same_answer_across_types():
    assert same_answer("7", "07", INT)
    assert same_answer("Blue|Red", "red|blue", SET)
    assert not same_answer(None, None, INT)


def test_object_word_after_a_label_is_dropped_only_when_unambiguous():
    t = {"answer_type": "set", "answer": "Blue|Green", "choices": ["Red", "Blue", "Green", "Purple"]}
    assert parse("ANSWER: blue line | green line", t) == "Blue|Green"
    assert is_correct(parse("ANSWER: Blue line, Green line", t), t)
    t1 = {"answer_type": "label", "answer": "Fig Point", "choices": ["Fig Point", "Elm Gate"]}
    assert parse("ANSWER: Fig Point station", t1) == "Fig Point"
    t2 = {"answer_type": "label", "answer": "Red Line", "choices": ["Red Line", "Red"]}
    assert parse("ANSWER: Red Line", t2) == "Red Line"
    t3 = {"answer_type": "label", "answer": "Lobby", "choices": ["Lobby", "Den"]}
    assert not is_correct(parse("ANSWER: Kitchen room", t3), t3)
