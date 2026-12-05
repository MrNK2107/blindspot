"""Strict answer parser (PLAN.md section 6, "Answer parsing").

The model must end its reply with a line ``ANSWER: <x>``. We take the *last*
such line, then normalise it according to the task's ``answer_type``:

* ``int``    -- exactly one integer (digits or a number word up to twenty).
* ``label``  -- case- and whitespace-normalised; mapped onto ``choices`` when given.
* ``yesno``  -- yes/no/true/false (and y/n) -> "yes" / "no".
* ``set``    -- order-insensitive; separators ``|`` ``,`` ``;`` and the word "and".

``parse`` returns the canonical string or ``None`` when the reply cannot be
parsed. Unparseable replies are scored as wrong and counted separately.
"""
from __future__ import annotations

import re
import unicodedata

from blindspot.schema import set_answer

# decoration a model may put around the marker / value: markdown bold, quotes, backticks
_STRIP_CHARS = " \t\"'`*_[](){}<>.!?:;"

_NUMBER_WORDS = {
    "zero": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}
_YES = {"yes", "y", "true", "yeah", "yep", "correct"}
_NO = {"no", "n", "false", "nope", "incorrect"}


def norm_label(s: str) -> str:
    """Case-fold, unify unicode quotes/dashes, collapse whitespace, strip decoration."""
    s = unicodedata.normalize("NFKC", str(s))
    s = (s.replace("‘", "'").replace("’", "'").replace("“", '"')
         .replace("”", '"').replace("–", "-").replace("—", "-"))
    s = re.sub(r"\s+", " ", s).strip().strip(_STRIP_CHARS).strip()
    return s.casefold()


_MARKER_RE = re.compile(r"\banswer\b\s*[*_`]*\s*[:：]", re.IGNORECASE)

def extract_answer(reply: str | None) -> str | None:
    """Return the raw text after the last ``ANSWER:`` marker (one line), or None.

    Tolerates markdown decoration ("**ANSWER:** 7", "> Answer: 7") and a marker
    mid-line ("so the final answer: 7"). An empty value after the marker is ignored.
    """
    if not reply:
        return None
    last = None
    for line in str(reply).splitlines():
        marks = list(_MARKER_RE.finditer(line))
        if not marks:
            continue
        value = line[marks[-1].end():].strip().strip("*_`").strip()
        if value:
            last = value
    return last


def _parse_int(raw: str) -> str | None:
    v = raw.strip().strip(_STRIP_CHARS).strip()
    if re.fullmatch(r"[+]?\d+", v):
        return str(int(v))
    nums = re.findall(r"(?<![\d.])-?\d+(?:\.\d+)?(?![\d.])", v)
    words = [w for w in re.findall(r"[a-z]+", v.casefold()) if w in _NUMBER_WORDS and w != "none"]
    if len(nums) == 1 and not words:
        n = nums[0]
        if "." in n:
            f = float(n)
            return str(int(f)) if f.is_integer() else None
        return str(int(n)) if not n.startswith("-") else None
    if not nums and len(words) == 1:
        return str(_NUMBER_WORDS[words[0]])
    if not nums and v.casefold() == "none":
        return "0"
    return None


# on a metro map a model may add the object word to a label ("Purple line", "Fig Point station")
_KIND_SUFFIX = re.compile(r"\s+(?:line|lines|station)$")


def _match_choice(value: str, choices) -> str:
    """Map a normalised value onto its canonical choice; unmatched values are returned as-is.
    A trailing "line"/"station" is dropped only when that alone gives
    exactly one choice, so "purple line" -> "Purple" but a real label "Red Line" stays itself."""
    if choices:
        for c in choices:
            if norm_label(c) == value:
                return c
        bare = _KIND_SUFFIX.sub("", value)
        if bare != value:
            hits = [c for c in choices if norm_label(c) == bare]
            if len(hits) == 1:
                return hits[0]
    return value


def _parse_label(raw: str, task: dict) -> str | None:
    v = norm_label(raw)
    if not v:
        return None
    return _match_choice(v, task.get("choices"))


def _parse_yesno(raw: str) -> str | None:
    v = norm_label(raw)
    if not v:
        return None
    if re.match(r"(no idea|not sure|no answer|no (?:image|information|diagram)|not enough|"
                r"cannot (?:tell|determine|see)|can't (?:tell|determine|see)|unknown)", v):
        return None
    first = re.split(r"[\s,.;:!-]+", v)[0]
    if first in _YES:
        return "yes"
    if first in _NO:
        return "no"
    return None


def _split_set(raw: str, choices) -> list[str]:
    """Split on | , ; first; split a piece on "and"/"&" only if it is not itself a choice."""
    known = {norm_label(c) for c in (choices or [])}
    out = []
    for piece in re.split(r"\s*[|,;]\s*", raw):
        n = norm_label(piece)
        if not n:
            continue
        if n in known:
            out.append(n)
            continue
        out.extend(norm_label(x) for x in re.split(r"\s+(?:and|&)\s+|^and\s+", piece, flags=re.IGNORECASE))
    return [p for p in out if p]


def _parse_set(raw: str, task: dict) -> str | None:
    choices = task.get("choices")
    parts = _split_set(raw, choices)
    if not parts:
        return None
    if len(parts) == 1 and parts[0] in ("none", "nothing", "empty"):
        return ""
    return set_answer(_match_choice(p, choices) for p in parts)


def parse(reply: str | None, task: dict) -> str | None:
    raw = extract_answer(reply)
    if raw is None:
        return None
    t = task.get("answer_type", "label")
    if t == "int":
        return _parse_int(raw)
    if t == "yesno":
        return _parse_yesno(raw)
    if t == "set":
        return _parse_set(raw, task)
    return _parse_label(raw, task)


def canonical(value: str | None, task: dict):
    """Comparable form of a parsed answer or a truth string."""
    if value is None:
        return None
    t = task.get("answer_type", "label")
    if t == "int":
        try:
            return int(str(value).strip())
        except ValueError:
            return None
    if t == "yesno":
        return _parse_yesno(str(value))
    if t == "set":
        return frozenset(norm_label(p) for p in str(value).split("|") if norm_label(p))
    return norm_label(value)


def same_answer(a: str | None, b: str | None, task: dict) -> bool:
    ca, cb = canonical(a, task), canonical(b, task)
    return ca is not None and ca == cb


def is_correct(parsed: str | None, task: dict) -> bool:
    if parsed is None:
        return False
    truths = [task["answer"]] + list(task.get("answer_alts") or [])
    return any(same_answer(parsed, t, task) for t in truths)
