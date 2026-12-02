"""Stage 3 - Clean: tidy names and emails, convert types, drop duplicates."""
from pipeline.base import PipelineContext, PipelineStage

# Filipino / Spanish name particles stay lower-case unless they start the name.
LOWERCASE_PARTICLES = {"de", "del", "dela", "delos", "las", "los", "y", "van", "von", "da"}


def smart_title(name: str) -> str:
    """'jUAN  dela cruz-santos' -> 'Juan dela Cruz-Santos'."""
    words = name.split()  # split() also collapses repeated spaces
    result = []
    for index, word in enumerate(words):
        lower = word.lower()
        if index > 0 and lower in LOWERCASE_PARTICLES:
            result.append(lower)
            continue
        result.append("-".join(part[:1].upper() + part[1:].lower() for part in word.split("-")))
    return " ".join(result)


def clean_rows(rows: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Return (clean rows, duplicates with reasons).

    Duplicate detection uses a set of emails; the first row for an email wins.
    """
    if not isinstance(rows, list):
        raise TypeError("clean_rows expects a list of dictionaries.")
    seen_emails: set[str] = set()
    first_row_of: dict[str, int] = {}
    cleaned, duplicates = [], []
    for row in rows:
        email = str(row.get("email", "")).strip().lower()
        if email in seen_emails:
            duplicates.append((row, f"Duplicate email {email} (first seen on row {first_row_of[email]})."))
            continue
        seen_emails.add(email)
        first_row_of[email] = row.get("_row", 0)
        cleaned.append({
            "_row": row.get("_row", 0),
            "full_name": smart_title(str(row.get("full_name", ""))),
            "email": email,
            "affiliation": " ".join(str(row.get("affiliation", "")).split()),
            "attended_minutes": int(str(row.get("attended_minutes", "0")).strip()),
        })
    return cleaned, duplicates


class CleanStage(PipelineStage):
    name = "Clean"

    def run(self, ctx: PipelineContext) -> list:
        cleaned, duplicates = clean_rows(ctx.rows)
        for row, reason in duplicates:
            ctx.reject(row, self.name, reason)
        return cleaned
