"""Export a seminar's attendee list as a CSV file the organizer can open in Excel."""
import csv
import io

# Column title in the file -> key in the attendee row from repository.list_attendees().
EXPORT_COLUMNS = (
    ("Full Name", "full_name"),
    ("Email", "email"),
    ("Affiliation", "affiliation"),
    ("Attended Minutes", "attended_minutes"),
    ("Attendance %", "attendance_pct"),
    ("Payment", "payment_status"),
    ("Certificate Code", "code"),
    ("Email Delivery", "delivery_status"),
)

# Excel runs a cell that starts with one of these as a formula, so a name like
# "=HYPERLINK(...)" typed by a participant could run when the organizer opens the file.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value) -> str:
    """Turn one value into text that is safe to put in a spreadsheet cell."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(FORMULA_STARTS):
        return "'" + text  # the leading apostrophe makes Excel show it as plain text
    return text


def build_attendees_csv(attendees: list[dict]) -> str:
    """Return the CSV text: one header row, then one row per attendee."""
    if not isinstance(attendees, list):
        raise TypeError("attendees must be a list of dicts")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([title for title, _ in EXPORT_COLUMNS])
    for attendee in attendees:
        writer.writerow([safe_cell(attendee.get(key)) for _, key in EXPORT_COLUMNS])
    return buffer.getvalue()


def export_filename(seminar_title: str) -> str:
    """attendees_<title>.csv with only letters, digits and underscores (max 40 characters)."""
    name = "".join(ch if ch.isalnum() else "_" for ch in seminar_title)[:40].strip("_")
    return f"attendees_{name or 'seminar'}.csv"
