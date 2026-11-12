"""
Unstuck: when a student says they're lost, the reply shrinks to one small step.

The shape is enforced here, in code, not left to the model: at most one question, at most 3
choices, and a "Pick for me" default among the quick replies. The detector is patterns plus the
counselor's own flag from the structured extras. This never runs on a care turn: the crisis and
distress path in counselor_service always wins and decides before this is asked.
"""

import re

MAX_CHOICES = 3
MAX_QUESTIONS = 1
PICK_FOR_ME = "Pick for me"

STUCK = re.compile(
    r"\b(idk|i\s*dunno|dont know|don't know what|i have no idea|no idea what|not sure where to start|"
    r"where (?:do|should) i (?:even )?(?:start|begin)|what do i even do|don'?t know what to do|"
    r"(?:so |too )?overwhelm\w*|too many (?:options|choices)|i'?m (?:so )?(?:lost|stuck|confused)|"
    r"i keep putting (?:this|it) off|i don'?t get (?:any of )?(?:this|it)|im so behind|i'?m so behind)\b",
    re.I,
)


def looks_stuck(text: str) -> bool:
    return bool(STUCK.search((text or "").replace("’", "'")))


def is_stuck(text: str, extras: dict | None = None) -> bool:
    """Patterns, or the counselor's own flag. Callers check care first; a care turn never gets here."""

    return looks_stuck(text) or bool((extras or {}).get("stuck"))


def _pieces(text: str) -> list[str]:
    """Sentences alternating with the whitespace between them, so paragraph breaks survive."""

    return re.split(r"(?<=[.!?])(\s+)", text.strip())


def limit_questions(reply: str, maximum: int = MAX_QUESTIONS) -> str:
    """Keep the first question; later question sentences are dropped (never cut mid-sentence)."""

    pieces = _pieces(reply)
    kept: list[str] = []
    asked = 0

    for i in range(0, len(pieces), 2):
        sentence = pieces[i]
        gap = pieces[i + 1] if i + 1 < len(pieces) else ""

        if not sentence:
            continue

        if sentence.endswith("?"):
            asked += 1

            if asked > maximum:
                continue

        kept.append(sentence + gap)

    return "".join(kept).strip() if kept else reply


def shape(reply: str, quick_replies: list[str]) -> tuple[str, list[str]]:
    """The reply with at most one question, and up to 3 quick replies that end with "Pick for me"."""

    options = [item for item in quick_replies if item.strip().lower() != PICK_FOR_ME.lower()]

    return limit_questions(reply), options[: MAX_CHOICES - 1] + [PICK_FOR_ME]


def question_count(text: str) -> int:
    return len(re.findall(r"\?", text))
