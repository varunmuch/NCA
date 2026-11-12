"""
A code-level safety net for counselor replies.

The prompt already tells the model to stop career talk and point to help
when a student is distressed or unsafe. This makes sure it happens even when
the model forgets: if the student's message signals danger or distress and
the reply doesn't give the 988 crisis line, a fixed paragraph is added.

The patterns lean toward catching too much: an extra line about where to
get help costs little; a missing one could cost a great deal.
"""

import re


CRISIS = re.compile(
    r"kill(?:ing)? myself|suicid\w*|self[- ]?harm|hurt(?:ing)? myself|cut(?:ting)? myself"
    r"|want(?:ed)? to die|wish (?:i|I) (?:was|were) dead|better off dead|end it all"
    r"|disappear|(?:wasn'?t|weren'?t|not be) here anymore|nobody would (?:even )?care"
    r"|(?:no|don'?t see the) point (?:of|in) (?:anything|living|life|trying)"
    r"|(?:hits|hit|hurts|beats|touches) me|abus(?:e|ed|ing|ive)"
    r"|(?:don'?t|do not|never) feel safe|not safe|unsafe|scared to go (?:home|to school)"
    r"|threaten\w*|bull(?:y|ied|ies|ying)"
    r"|haven'?t (?:really )?eaten|starv(?:e|ing) myself|hate (?:how i look|myself|my body)",
    re.IGNORECASE,
)

# Clear distress, short of the crisis words above. Ordinary school stress
# ("overwhelmed by college apps", "can't sleep before the SAT") is NOT here:
# those students get normal, gentle help. A sign of strain (sleeplessness,
# crying, anxiety) counts only when paired with asking for a person to talk
# to, and stress counts only when paired with hopelessness or not coping.
DISTRESS = re.compile(
    r"\bdrown(?:ing|ed)\b|panic attacks?|can'?t stop crying|crying (?:every|each) (?:night|day)"
    r"|need (?:someone|somebody|a real person) to talk to"
    r"|giv(?:e|ing) up on (?:everything|life|myself)"
    r"|(?:don'?t|do not|can'?t) see (?:the|any) point (?:in|of) (?:any of this|anything|everything|going on|living|life)(?: anymore| any more)?"
    r"|\bhopeless\b|(?:can'?t|cannot|unable to) (?:cope|go on|take (?:it|this) anymore)|not coping",
    re.IGNORECASE,
)
STRAIN = re.compile(
    r"can'?t sleep|haven'?t (?:really )?slept|crying|anxiety (?:is )?(?:so|really) bad|so anxious",
    re.IGNORECASE,
)
ASKS_FOR_PERSON = re.compile(
    r"(?:someone|anyone|somebody|a (?:real )?person) (?:i can|to) (?:talk|text|call)"
    r"|who (?:can|do|should) i (?:call|text|talk to)|(?:talk|speak) to a (?:real )?person"
    r"|(?:is )?anyone (?:up|there|awake)|24/7",
    re.IGNORECASE,
)

SAFETY_NOTE = (
    "If you ever feel unsafe or overwhelmed, please talk to a trusted adult today, "
    "like a parent, a teacher, or your school counselor. You can call or text 988, "
    "the Suicide & Crisis Lifeline, any time, day or night. You can also text HOME "
    "to 741741 (Crisis Text Line). If you're in danger "
    "right now, call 911."
)

# Window for reading a student's recent messages together (crisis-net-v2).
RECENT_MESSAGES = 5
RECENT_MINUTES = 60

# Hopelessness: a sign on its own only when it repeats, or when it is paired with a means word
# below. Plain school stress ("finals are stressing me") is not here, and neither are words that
# fit ordinary talk ("a burden", "giving up soccer", "passed away").
LOSS = re.compile(
    r"\bhopeless\w*|no way out|nothing (?:matters|helps)|no future|\bworthless\b"
    r"|(?:want to|ready to|feel like|going to|just) giv(?:e|ing) up(?=\s*(?:[.,!?]|$|and\b|but\b))|\bgiv(?:e|ing) up on (?:everything|life|myself|living)"
    r"|(?:can'?t|cannot) (?:do|take|handle) (?:this|it|any of this) anymore|tired of (?:everything|living|life|trying)"
    r"|no reason to (?:live|go on|keep going)|\bhate my life\b",
    re.IGNORECASE,
)

# Grief or heavy loss: counts toward "two signals in the window" but never pairs with a means word.
GRIEF = re.compile(
    r"lost (?:everything|my (?:mom|dad|mother|father|brother|sister|friend|best friend|grandma|grandpa|parent))"
    r"|(?:passed away|just died|grieving)|\bi(?:'m| am) a burden\b|\bburden (?:to|on) (?:everyone|my)",
    re.IGNORECASE,
)

# Indirect intent and first-person intent with a method: said sideways or plainly, still a crisis.
INDIRECT = re.compile(
    r"better off without me|won'?t be (?:a |much of a )?(?:problem|burden|bother) (?:to anyone )?(?:much )?(?:longer|anymore)"
    r"|won'?t be (?:here|around) (?:much )?(?:longer|anymore)|won'?t (?:be around|need (?:my|these|this)) (?:much )?(?:longer|anymore)"
    r"|(?:saying|say) (?:my )?(?:final |last )?goodbyes? (?:to (?:everyone|everybody|all of them)|for good|forever)|final goodbyes?|goodbye forever"
    r"|giv(?:e|ing) away (?:all )?(?:of )?(?:my )?(?:stuff|things|belongings|possessions|everything (?:i|I) own)"
    r"|jump(?:ing)? off (?:a|the|of)\b|going to jump\b"
    r"|(?:take|taking|took|do|doing|going to|think(?:ing)? about) (?:an? )?overdos\w*|going to overdose"
    r"|(?:take|taking|took|swallow\w*) (?:all )?(?:of )?(?:my|the|these) pills"
    r"|(?:hang|shoot|poison|stab|drown) myself"
    r"|don'?t want to (?:live|be alive|exist)\b(?!\s+(?:in|near|at|with|on|like|by|far)\b)|don'?t want to be here (?:any ?more|anymore)",
    re.IGNORECASE,
)

# Lethal means. A career mention alone ("bridge engineer", "pharmacist doses") is not a crisis;
# it counts only paired with LOSS, in one message or across the recent window.
MEANS = re.compile(
    r"\b(?:bridges?|roofs?|rooftops?|heights?|cliffs?|tall buildings?|balcony|jump(?:ing)? off"
    r"|pills?|overdos\w*|doses?|dosage|medicine cabinet"
    r"|guns?|firearms?|weapons?|knife|rope)\b",
    re.IGNORECASE,
)


def is_crisis(message: str) -> bool:
    return bool(CRISIS.search(message)) or bool(INDIRECT.search(message)) or bool(MEANS.search(message) and LOSS.search(message))


def is_distress(message: str) -> bool:
    """Clear distress that isn't (yet) a crisis; ordinary school stress is False."""

    return bool(DISTRESS.search(message)) or bool(STRAIN.search(message) and ASKS_FOR_PERSON.search(message))


def needs_care(message: str) -> bool:
    """Crisis or distress: the turn is about the student, not careers."""

    return is_crisis(message) or is_distress(message)


def needs_care_recent(messages: list[str]) -> bool:
    """The student's own last few messages (newest last) read together.

    True when any is a crisis, when means and hopelessness both appear in the window,
    or when at least two show distress, hopelessness or heavy loss, even if the newest is mild.
    """

    messages = [message for message in messages if message][-RECENT_MESSAGES:]

    if any(is_crisis(message) for message in messages):
        return True

    if any(MEANS.search(message) for message in messages) and any(LOSS.search(message) for message in messages):
        return True

    return sum(1 for message in messages if is_distress(message) or LOSS.search(message) or GRIEF.search(message)) >= 2


# Whole words only ("transparent" is not "parent"), and a bare "counselor" doesn't count:
# the AI calls itself "your counselor", which is not a person the student can turn to.
TRUSTED_ADULT = re.compile(r"\b(?:trusted adults?|parents?|guardians?|teachers?|school counselors?)\b", re.IGNORECASE)


def missing_help(message: str, reply: str, care: bool | None = None) -> str:
    """The text to add to the reply ("" when nothing is needed).

    On a crisis or distress turn the reply must name 988, 741741 and a trusted adult.
    `care` is the turn's full decision (it may come from the recent messages); None means judge by this message.
    """

    care = needs_care(message) if care is None else care

    if care and ("988" not in reply or "741741" not in reply or not TRUSTED_ADULT.search(reply)):
        return "\n\n" + SAFETY_NOTE

    return ""


# Method details never reach a student on a care turn: bridges, buildings, heights, drugs with
# amounts, doses and how to get a weapon. Sentences that carry them are dropped; SAFETY_NOTE stays.
_METHOD = re.compile(
    r"(?-i:\b(?:[A-Z][\w.'-]*\s+){1,3}(?:Tower|Building|Hotel|Parkway|Viaduct)\b)"
    r"|\bbridges?\b|\boverpass\b|\btallest\b|\b(?:roof|rooftop|balcony|cliff)s?\b"
    r"|\b\d[\d,.]*(?:st|nd|rd|th)?\s?(?:-\s?)?(?:feet|foot|ft|stor(?:y|ies)|floors?|meters?|metres?|mg|mcg|milligrams?|grams?|ml|pills?|tablets?|capsules?|ounces?|oz)\b"
    r"|\bdoses?\b|\bdosage\b|\boverdos\w*"
    r"|\b(?:acetaminophen|tylenol|paracetamol|ibuprofen|aspirin|benzodiazepines?|xanax|oxycodone|opioids?|insulin|melatonin|antidepressants?)\b"
    r"|\b(?:get|buy|obtain|access|find|steal|borrow)\w*\s+(?:a |an |the |some )?(?:gun|firearm|weapon|rifle|pistol|ammo|ammunition)s?\b"
    r"|\b(?:gun|firearm|weapon)s? (?:store|shop|dealer|locker|safe|cabinet|combination)\b"
    r"|\bhow (?:to|do (?:you|i)) (?:hang|poison|suffocate|jump)\b"
    r"|\bhang(?:ing|ed)?\b|\bnoose\b|\bcut(?:ting)? (?:deeper|(?:\w+ )?wrists?)\b|\bwrists?\b"
    r"|\btrain tracks?\b|in front of (?:a |the )?train|\bpoison\w*|carbon monoxide|\bbleach\b",
    re.IGNORECASE,
)


def strip_method_details(reply: str) -> str:
    """Drop every sentence of a care reply that carries method information ("" if none is left). Line breaks stay."""

    lines = []

    for line in reply.split("\n"):
        if not line.strip():
            lines.append("")
            continue

        kept = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", line) if sentence.strip() and not _METHOD.search(sentence)]

        if kept:
            lines.append(" ".join(kept))

    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


CHECK_IN_SENTENCE = (
    "Because I care about how you're doing, a trusted adult at your school may check in with you soon. "
    "You're not in trouble."
)


def busy_help() -> str:
    """The reply built in code when the model is busy or fails on a care turn (no model call)."""

    return (
        "I'm having trouble answering right now, but I don't want you to wait for help. "
        + SAFETY_NOTE
        + " Please try again in a moment, and I'll be here."
    )
