"""Stage 1 - Acquire: read the participant / attendance CSV."""
import csv
import io
from pathlib import Path

from errors import AcquireError
from pipeline.base import PipelineContext, PipelineStage

REQUIRED_HEADERS = ("full_name", "email", "attended_minutes")
MAX_ROWS = 5000

# Different spreadsheets name the same column differently.
HEADER_ALIASES = {
    "name": "full_name", "fullname": "full_name", "participant": "full_name",
    "participant_name": "full_name", "e-mail": "email", "email_address": "email",
    "minutes": "attended_minutes", "minutes_attended": "attended_minutes",
    "attendance_minutes": "attended_minutes", "school": "affiliation",
    "organization": "affiliation", "company": "affiliation",
}


def normalize_header(header: str) -> str:
    key = (header or "").strip().lower().replace(" ", "_")
    return HEADER_ALIASES.get(key, key)


def decode_upload(data: bytes) -> str:
    """Uploaded bytes -> text. Excel on Windows often saves cp1252, not UTF-8."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise AcquireError("The file is not a readable text CSV.")


def read_participant_csv(text: str) -> list[dict]:
    """Parse CSV text into a list of row dictionaries with normalized headers."""
    if not isinstance(text, str):
        raise TypeError("CSV content must be text.")
    if not text.strip():
        raise AcquireError("The CSV file is empty.")

    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise AcquireError("The CSV file has no header row.")
    headers = [normalize_header(h) for h in reader.fieldnames]
    missing = [h for h in REQUIRED_HEADERS if h not in headers]
    if missing:
        raise AcquireError(f"Missing column(s): {', '.join(missing)}. "
                           f"Required: {', '.join(REQUIRED_HEADERS)}.")

    rows = []
    for line_number, raw in enumerate(reader, start=2):  # line 1 is the header
        if len(rows) >= MAX_ROWS:
            break
        row = {normalize_header(k): (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(row.values()):
            continue  # skip blank lines
        row["_row"] = line_number
        rows.append(row)
    return rows


class AcquireStage(PipelineStage):
    name = "Acquire"

    def __init__(self, path: str | Path | None = None, text: str | None = None):
        if path is None and text is None:
            raise AcquireError("Give a CSV path or CSV text.")
        self._path = Path(path) if path is not None else None
        self._text = text

    def run(self, ctx: PipelineContext) -> list:
        text = self._text
        if text is None:
            try:
                with open(self._path, encoding="utf-8-sig", newline="") as fh:
                    text = fh.read()
            except FileNotFoundError as exc:
                raise AcquireError(f"File not found: {self._path}") from exc
        rows = read_participant_csv(text)
        ctx.stats["rows_read"] = len(rows)
        return rows
