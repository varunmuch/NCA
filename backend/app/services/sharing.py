"""
The student's choice to show their confirmed facts to staff (default off).

Stored in `student_sharing`, which staff code can read without the memory row-level-security
student (memory_settings is under FORCE RLS and cannot be). The row holds one boolean and
never text. Students change it only through their own session; staff only read it.
"""

import re

from sqlalchemy import text

# Only these fact categories can ever reach staff. Everything else (preferences, constraints
# such as money, transport or caregiving, location, grades read from a scan, and any category
# added later) stays private by default.
STAFF_FACT_CATEGORIES = frozenset({
    "grade_level", "favorite_subjects", "interests", "hobbies", "skills", "strengths",
    "career_interests", "activities", "experience", "courses", "achievements", "academic_goals",
})

# A second net on the text itself: a career-looking category can still hold a special-category
# fact (health, mental health, disability, family, sexuality or gender, religion, immigration,
# justice involvement, abuse or self-harm, money). It FAILS SAFE: it hides anything that looks
# personal, so it will hide some innocent facts, and it is not a guarantee that no personal fact
# gets through. Stems use \w* and every term sits inside word boundaries.
_TERMS = (
    # health and mental health
    r"health\w*", r"medic\w*", r"illness\w*", r"\w*sick\w*", r"cancer\w*", r"diabet\w*", r"asthma\w*",
    r"anxi\w*", r"depress\w*", r"therap\w*", r"mental\w*", r"ptsd", r"ocd", r"bipolar\w*", r"eating disorder\w*",
    r"disorder\w*", r"trauma\w*", r"panic\w*", r"suicid\w*", r"self[- ]?harm\w*", r"cutting myself", r"hopeless\w*",
    r"disabilit\w*", r"disabled", r"adhd", r"autis\w*", r"dyslex\w*", r"learning (?:disabilit\w*|difference\w*)",
    r"iep", r"504", r"pregnan\w*", r"surgery", r"seizure\w*",
    # family and caregivers
    r"family", r"families", r"parent\w*", r"mom(?:s|my)?", r"mother\w*", r"dad\w*", r"father\w*", r"brother\w*", r"sister\w*",
    r"sibling\w*", r"step\w*", r"grand\w*", r"guardian\w*", r"foster\w*", r"adopt\w*", r"custody", r"divorc\w*",
    r"caregiv\w*", r"caring for", r"babysit\w*", r"raises? me", r"raised me", r"homeless\w*", r"orphan\w*",
    r"aunt\w*", r"uncle\w*", r"cousin\w*", r"mam[aá]", r"mami", r"pap[aá]", r"papi", r"abuel\w*", r"herman[oa]s?",
    r"t[ií][oa]s?", r"madre", r"padre", r"familia",
    # sexuality and gender
    r"gay", r"lesbian", r"bisexual\w*", r"trans", r"transgender\w*", r"nonbinary", r"non-binary", r"lgbt\w*",
    r"queer", r"sexual\w*", r"gender\w*", r"pansexual\w*", r"asexual\w*",
    # religion
    r"relig\w*", r"church\w*", r"mosque\w*", r"temple\w*", r"synagogue\w*", r"faith\w*", r"muslim\w*",
    r"christian\w*", r"jewish", r"hindu\w*", r"bible", r"quran", r"koran", r"catholic\w*", r"buddhis\w*",
    r"sikh\w*", r"pray\w*", r"god", r"islam\w*", r"atheis\w*", r"mormon\w*",
    # immigration
    r"immigra\w*", r"visa", r"undocumented", r"citizen\w*", r"asylum", r"refugee\w*", r"daca", r"green card",
    r"deport\w*",
    # justice involvement
    r"prison\w*", r"jail\w*", r"detention", r"probation", r"arrest\w*", r"juvenile", r"incarcerat\w*",
    # abuse
    r"abus\w*", r"assault\w*", r"violen\w*", r"bully\w*", r"bullied", r"neglect\w*",
    # money
    r"poor", r"poverty", r"income", r"rent", r"food stamps?", r"snap", r"free lunch", r"reduced lunch", r"bills?",
    r"debt\w*", r"afford\w*", r"broke", r"welfare", r"evict\w*",
    # emotions that signal distress
    r"anxious", r"depressed", r"lonely", r"scared", r"afraid",
)
_SPECIAL = re.compile(r"(?<!\w)(?:" + "|".join(_TERMS) + r")(?!\w)", re.IGNORECASE)


def staff_visible(fact: dict) -> bool:
    """A confirmed, career-relevant fact with no special-category wording."""
    return (
        fact.get("status") == "confirmed"
        and fact.get("category") in STAFF_FACT_CATEGORIES
        and not _SPECIAL.search(str(fact.get("value") or ""))
    )


def _factory():
    from app.core.database import AsyncSessionLocal

    return AsyncSessionLocal


async def get_sharing(student_id: str, *, factory=None) -> bool:
    async with (factory or _factory())() as db:
        row = (await db.execute(
            text("SELECT share_facts_with_staff FROM student_sharing WHERE student_id = :s"), {"s": student_id}
        )).first()
    return bool(row[0]) if row else False


async def set_sharing(student_id: str, share: bool, *, factory=None) -> bool:
    async with (factory or _factory())() as db:
        await db.execute(text("""
            INSERT INTO student_sharing (student_id, share_facts_with_staff) VALUES (:s, :v)
            ON CONFLICT (student_id) DO UPDATE SET share_facts_with_staff = :v, updated_at = now()"""),
            {"s": student_id, "v": share})
        await db.commit()
    return share
