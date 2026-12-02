"""Mail-merge for certificate text: fills {placeholders} with attendee data."""
import re

from errors import TemplateError

PLACEHOLDER = re.compile(r"\{([^{}]*)\}")

# Lookup table: placeholder -> what it means (shown on the template editor).
PLACEHOLDERS = {
    "name": "Attendee's full name",
    "seminar": "Seminar title",
    "date": "Event date, e.g. December 5, 2026",
    "venue": "Venue or platform",
    "speaker": "Speaker or resource person",
    "hours": "Time attended, e.g. 2 hours and 30 minutes",
    "code": "Unique certificate code",
    "organizer": "Organizer's name",
}

DEFAULT_HEADING = "Certificate of Participation"
DEFAULT_BODY = (
    "This certifies that {name} attended {seminar}, held on {date} at {venue}, "
    "and completed {hours} of the program."
)

MONTHS = (
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
)


def placeholders_in(text: str) -> list[str]:
    """Names used in the template, in order, without repeats."""
    seen = []
    for name in PLACEHOLDER.findall(text):
        key = name.strip().lower()
        if key not in seen:
            seen.append(key)
    return seen


def check_template(text: str) -> None:
    """Raise TemplateError for unknown placeholders or stray braces."""
    if not isinstance(text, str) or not text.strip():
        raise TemplateError("Template text cannot be empty.")
    if text.count("{") != text.count("}"):
        raise TemplateError("Every { needs a matching }.")
    unknown = [name for name in placeholders_in(text) if name not in PLACEHOLDERS]
    if unknown:
        allowed = ", ".join("{" + key + "}" for key in PLACEHOLDERS)
        raise TemplateError(f"Unknown placeholder {{{unknown[0]}}}. Use one of: {allowed}.")


def render(text: str, values: dict) -> str:
    """Replace each {placeholder} with its value."""
    check_template(text)

    def substitute(match: re.Match) -> str:
        key = match.group(1).strip().lower()
        value = values.get(key)
        if value is None or str(value).strip() == "":
            raise TemplateError(f"No value for {{{key}}}.")
        return str(value)

    return PLACEHOLDER.sub(substitute, text)


def pretty_date(iso_date: str) -> str:
    """'2026-12-05' -> 'December 5, 2026'. Returns the input if it is not ISO."""
    try:
        year, month, day = (int(part) for part in iso_date.split("-"))
        return f"{MONTHS[month - 1]} {day}, {year}"
    except (ValueError, IndexError, AttributeError):
        return iso_date
