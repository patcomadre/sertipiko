"""Seminar, Attendee and Certificate domain classes (business rules)."""
from dataclasses import dataclass, field


@dataclass
class Seminar:
    id: int | None
    title: str
    event_date: str
    duration_minutes: int
    min_attendance_pct: int = 80
    speaker: str = ""
    venue: str = ""
    fee: float = 0.0
    organizer_id: int | None = None

    def required_minutes(self) -> int:
        """Minutes an attendee must stay to earn a certificate (rounded up).

        Uses integer arithmetic only: ceil(a * b / 100) == (a * b + 99) // 100.
        """
        return (self.duration_minutes * self.min_attendance_pct + 99) // 100

    def is_paid_event(self) -> bool:
        return self.fee > 0

    @classmethod
    def from_row(cls, row) -> "Seminar":
        return cls(
            id=row["id"], title=row["title"], event_date=row["event_date"],
            duration_minutes=row["duration_minutes"],
            min_attendance_pct=row["min_attendance_pct"], speaker=row["speaker"],
            venue=row["venue"], fee=row["fee"], organizer_id=row["organizer_id"],
        )


@dataclass
class Attendee:
    full_name: str
    email: str
    attended_minutes: int
    affiliation: str = ""
    id: int | None = None
    _attendance_pct: float = field(default=0.0, repr=False)

    def attendance_pct(self, seminar: Seminar) -> float:
        """Percentage of the seminar this attendee stayed for, capped at 100."""
        if seminar.duration_minutes <= 0:
            return 0.0
        pct = self.attended_minutes / seminar.duration_minutes * 100
        self._attendance_pct = round(min(pct, 100.0), 2)
        return self._attendance_pct

    def is_eligible(self, seminar: Seminar) -> bool:
        return self.attended_minutes >= seminar.required_minutes()


def attendance_distribution(minutes_list: list[int], seminar: Seminar, step: int = 20) -> list[dict]:
    """Group attendees into attendance-% bands for the seminar page chart.

    Returns one dict per band, e.g. {"label": "80-100%", "count": 12, "eligible": 12,
    "pct_of_max": 100}. 100% falls into the last band. "eligible" counts the people
    in that band who stayed long enough for a certificate.
    """
    if step <= 0 or 100 % step:
        raise ValueError("step must divide 100")
    band_count = 100 // step
    bands = [{"label": f"{i * step}-{(i + 1) * step - (0 if i == band_count - 1 else 1)}%",
              "count": 0, "eligible": 0} for i in range(band_count)]
    required = seminar.required_minutes()
    for minutes in minutes_list:
        if seminar.duration_minutes <= 0:
            continue
        pct = min(minutes * 100 // seminar.duration_minutes, 100)
        band = bands[min(pct // step, band_count - 1)]
        band["count"] += 1
        if minutes >= required:
            band["eligible"] += 1
    biggest = max((b["count"] for b in bands), default=0)
    for band in bands:
        band["pct_of_max"] = round(band["count"] / biggest * 100) if biggest else 0
    return bands


def format_hours(minutes: int) -> str:
    """Turn 150 into '2 hours and 30 minutes' (uses // and %)."""
    hours, mins = minutes // 60, minutes % 60
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if mins:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return " and ".join(parts) if parts else "0 minutes"


@dataclass
class Certificate:
    code: str
    attendee_name: str
    seminar_title: str
    event_date: str
    attendance_pct: float
    issued_at: str = ""

    def summary(self) -> str:
        return f"{self.attendee_name} — {self.seminar_title} ({self.event_date})"
