"""
Past-dated plan items. A step like "Sign up for the PSAT in October" is wrong to show as a
current step on Nov 12. This only reads the item's own words (an explicit date, or a month with
no year) and flags it as past; nothing is deleted, so history stays. Month-only mentions use the
school year (August to July): "October" is past in November but upcoming in February.
"""

import re
from datetime import date

MONTHS = {name: i + 1 for i, name in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"])}
SHORT = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12}
ALL = {**MONTHS, **SHORT}
NAME = "|".join(sorted(ALL, key=len, reverse=True))
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
FULL = re.compile(rf"\b({NAME})\.? (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", re.I)
DAY = re.compile(rf"\b({NAME})\.? (\d{{1,2}})(?:st|nd|rd|th)?\b(?!,? \d{{4}})", re.I)
MONTH_ONLY = re.compile(rf"\b(?:in|by|before|during|this|every|on)\s+(?:early |mid-?|late )?({NAME})\b(?:\s+(\d{{4}}))?", re.I)


def _position(month: int) -> int:
    """Months in school-year order: August is 0, July is 11."""

    return (month - 8) % 12


def _school_start(today: date) -> int:
    return today.year if today.month >= 8 else today.year - 1


def _year_of(month: int, today: date) -> int:
    return _school_start(today) + (1 if month < 8 else 0)


def is_past(text: str, today: date) -> bool:
    """True when every date or month the text names is already behind today (text with none is never past)."""

    found: list[bool] = []

    for y, m, d in ISO.findall(text or ""):
        try:
            found.append(date(int(y), int(m), int(d)) < today)
        except ValueError:
            continue

    for name, day, year in FULL.findall(text or ""):
        try:
            found.append(date(int(year), ALL[name.lower()], int(day)) < today)
        except ValueError:
            continue

    for name, day in DAY.findall(text or ""):
        month = ALL[name.lower()]

        try:
            found.append(date(_year_of(month, today), month, int(day)) < today)
        except ValueError:
            continue

    stripped = DAY.sub("", FULL.sub("", text or ""))

    for name, year in MONTH_ONLY.findall(stripped):
        month = ALL[name.lower()]

        if year:
            found.append((int(year), month) < (today.year, today.month))
        else:
            found.append(_position(month) < _position(today.month))

    return bool(found) and all(found)


def flag_content(content: dict | None, today: date) -> dict | None:
    """A copy of plan content where each past-dated item carries past=True. Nothing is removed."""

    if not isinstance(content, dict):
        return content

    flagged = dict(content)

    for key, value in content.items():
        if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            flagged[key] = [{**item, "past": True} if is_past(f"{item.get('title', '')} {item.get('text', '')}", today) else item for item in value]

    return flagged
