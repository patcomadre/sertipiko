"""All database reads and writes. Functions take a connection first (SQLite or PostgreSQL).

Every query uses ? placeholders: values are sent to SQLite separately from
the SQL text, so a name like  Robert'); DROP TABLE users;--  is just text.
"""
import json
from datetime import date, datetime, timezone

from errors import DuplicateRecordError, NotFoundError, ValidationError
from models import Attendee, Seminar, User, format_hours
from models.user import ROLES
from pipeline.validate import EMAIL_PATTERN, validate_attendee_fields
from services.database import IntegrityError
from services.certificate_codes import generate_unique_code
from services.template_renderer import (
    DEFAULT_BODY, DEFAULT_HEADING, check_template, pretty_date,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _as_dicts(rows) -> list[dict]:
    return [dict(row) for row in rows]


# =========================================================================
# Users
# =========================================================================

def validate_user_input(data: dict) -> dict:
    full_name = " ".join(str(data.get("full_name", "")).split())
    email = str(data.get("email", "")).strip().lower()
    role = str(data.get("role", "")).strip().lower()
    organization = " ".join(str(data.get("organization", "")).split())
    if not 2 <= len(full_name) <= 100:
        raise ValidationError("Full name must be 2 to 100 characters.", "full_name")
    if not EMAIL_PATTERN.match(email):
        raise ValidationError("Enter a valid email address.", "email")
    if role not in ROLES:
        raise ValidationError("Choose a role: organizer or participant.", "role")
    if len(organization) > 120:
        raise ValidationError("Organization must be 120 characters or fewer.", "organization")
    return {"full_name": full_name, "email": email, "role": role, "organization": organization}


def create_user(conn, data: dict) -> int:
    clean = validate_user_input(data)
    password_hash = User.hash_password(data.get("password", ""))
    try:
        cur = conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role, organization) VALUES (?, ?, ?, ?, ?)",
            (clean["full_name"], clean["email"], password_hash, clean["role"], clean["organization"]),
        )
    except IntegrityError as exc:
        raise DuplicateRecordError("An account with that email already exists.") from exc
    conn.commit()
    return cur.lastrowid


def get_user(conn, user_id: int) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return User.from_row(row) if row else None


def get_user_by_email(conn, email: str) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    return User.from_row(row) if row else None


def count_users_by_role(conn) -> dict:
    rows = conn.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role").fetchall()
    return {row["role"]: row["n"] for row in rows}


# =========================================================================
# Seminars and templates
# =========================================================================

def validate_seminar_input(data: dict) -> dict:
    title = " ".join(str(data.get("title", "")).split())
    if not 3 <= len(title) <= 150:
        raise ValidationError("Title must be 3 to 150 characters.", "title")
    event_date = str(data.get("event_date", "")).strip()
    try:
        date.fromisoformat(event_date)
    except ValueError as exc:
        raise ValidationError("Event date must be a real date (YYYY-MM-DD).", "event_date") from exc
    try:
        duration = int(str(data.get("duration_minutes", "")).strip())
    except ValueError as exc:
        raise ValidationError("Duration must be a whole number of minutes.", "duration_minutes") from exc
    if not 1 <= duration <= 1440:
        raise ValidationError("Duration must be 1 to 1440 minutes (24 hours).", "duration_minutes")
    try:
        min_pct = int(str(data.get("min_attendance_pct", 80)).strip() or 80)
    except ValueError as exc:
        raise ValidationError("Minimum attendance must be a whole number.", "min_attendance_pct") from exc
    if not 1 <= min_pct <= 100:
        raise ValidationError("Minimum attendance must be 1 to 100 percent.", "min_attendance_pct")
    try:
        fee = round(float(str(data.get("fee", 0)).strip() or 0), 2)
    except ValueError as exc:
        raise ValidationError("Fee must be a number.", "fee") from exc
    if fee < 0 or fee > 100000:
        raise ValidationError("Fee must be from 0 to 100,000 pesos.", "fee")
    if 0 < fee < 20:
        raise ValidationError("Paid seminars must cost at least PHP 20 (online payment minimum).", "fee")
    return {
        "title": title,
        "speaker": " ".join(str(data.get("speaker", "")).split())[:120],
        "venue": " ".join(str(data.get("venue", "")).split())[:150],
        "event_date": event_date,
        "duration_minutes": duration,
        "min_attendance_pct": min_pct,
        "fee": fee,
    }


def create_seminar(conn, organizer_id: int, data: dict) -> int:
    clean = validate_seminar_input(data)
    cur = conn.execute(
        """INSERT INTO seminars (organizer_id, title, speaker, venue, event_date,
               duration_minutes, min_attendance_pct, fee) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (organizer_id, clean["title"], clean["speaker"], clean["venue"], clean["event_date"],
         clean["duration_minutes"], clean["min_attendance_pct"], clean["fee"]),
    )
    seminar_id = cur.lastrowid
    organizer = get_user(conn, organizer_id)
    conn.execute(
        """INSERT INTO certificate_templates (seminar_id, heading, body, signatory_name, signatory_title)
           VALUES (?, ?, ?, ?, ?)""",
        (seminar_id, DEFAULT_HEADING, DEFAULT_BODY, organizer.full_name if organizer else "", "Seminar Organizer"),
    )
    conn.commit()
    return seminar_id


def update_seminar(conn, seminar_id: int, data: dict) -> None:
    clean = validate_seminar_input(data)
    conn.execute(
        """UPDATE seminars SET title = ?, speaker = ?, venue = ?, event_date = ?,
               duration_minutes = ?, min_attendance_pct = ?, fee = ? WHERE id = ?""",
        (clean["title"], clean["speaker"], clean["venue"], clean["event_date"],
         clean["duration_minutes"], clean["min_attendance_pct"], clean["fee"], seminar_id),
    )
    # The rule may have changed, so re-check every attendee's certificate.
    for row in conn.execute("SELECT id FROM attendees WHERE seminar_id = ?", (seminar_id,)).fetchall():
        sync_certificate(conn, row["id"], commit=False)
    conn.commit()


def delete_seminar(conn, seminar_id: int) -> None:
    conn.execute("DELETE FROM seminars WHERE id = ?", (seminar_id,))
    conn.commit()


SEMINAR_SELECT = """
    SELECT s.*, u.full_name AS organizer_name, u.organization AS organizer_org,
           (SELECT COUNT(*) FROM attendees a WHERE a.seminar_id = s.id) AS attendee_count,
           (SELECT COUNT(*) FROM certificates c JOIN attendees a ON a.id = c.attendee_id
             WHERE a.seminar_id = s.id) AS certificate_count
      FROM seminars s JOIN users u ON u.id = s.organizer_id
"""


def get_seminar(conn, seminar_id: int) -> dict:
    row = conn.execute(SEMINAR_SELECT + " WHERE s.id = ?", (seminar_id,)).fetchone()
    if row is None:
        raise NotFoundError("Seminar not found.")
    return dict(row)


def list_seminars(conn, organizer_id: int | None = None) -> list[dict]:
    if organizer_id is None:
        rows = conn.execute(SEMINAR_SELECT + " ORDER BY s.event_date DESC, s.id DESC").fetchall()
    else:
        rows = conn.execute(SEMINAR_SELECT + " WHERE s.organizer_id = ? ORDER BY s.event_date DESC, s.id DESC",
                            (organizer_id,)).fetchall()
    return _as_dicts(rows)


def get_template(conn, seminar_id: int) -> dict:
    row = conn.execute("SELECT * FROM certificate_templates WHERE seminar_id = ?", (seminar_id,)).fetchone()
    if row is None:
        raise NotFoundError("Template not found.")
    return dict(row)


def save_template(conn, seminar_id: int, data: dict) -> None:
    heading = " ".join(str(data.get("heading", "")).split())
    body = " ".join(str(data.get("body", "")).split())
    color = str(data.get("accent_color", "#1f4e79")).strip()
    if not 3 <= len(heading) <= 80:
        raise ValidationError("Heading must be 3 to 80 characters.", "heading")
    if len(body) > 600:
        raise ValidationError("Body must be 600 characters or fewer.", "body")
    check_template(body)
    if "{" in heading:
        check_template(heading)
    if not (len(color) == 7 and color.startswith("#")
            and all(ch in "0123456789abcdefABCDEF" for ch in color[1:])):
        raise ValidationError("Accent color must look like #1f4e79.", "accent_color")
    conn.execute(
        """UPDATE certificate_templates SET heading = ?, body = ?, signatory_name = ?,
               signatory_title = ?, accent_color = ? WHERE seminar_id = ?""",
        (heading, body, " ".join(str(data.get("signatory_name", "")).split())[:80],
         " ".join(str(data.get("signatory_title", "")).split())[:80], color, seminar_id),
    )
    conn.commit()


def save_signature(conn, seminar_id: int, signature_png: str) -> None:
    """Store (or, with "", remove) the signature image drawn above the signatory line."""
    conn.execute("UPDATE certificate_templates SET signature_png = ? WHERE seminar_id = ?",
                 (signature_png, seminar_id))
    conn.commit()


# =========================================================================
# Attendees and certificates
# =========================================================================

ATTENDEE_SELECT = """
    SELECT a.*, c.code, c.attendance_pct, c.issued_at,
           (SELECT d.status FROM deliveries d WHERE d.certificate_id = c.id
             ORDER BY d.id DESC LIMIT 1) AS delivery_status
      FROM attendees a LEFT JOIN certificates c ON c.attendee_id = a.id
"""


def list_attendees(conn, seminar_id: int) -> list[dict]:
    rows = conn.execute(ATTENDEE_SELECT + " WHERE a.seminar_id = ? ORDER BY a.full_name", (seminar_id,)).fetchall()
    return _as_dicts(rows)


def get_attendee(conn, attendee_id: int) -> dict:
    row = conn.execute(ATTENDEE_SELECT + " WHERE a.id = ?", (attendee_id,)).fetchone()
    if row is None:
        raise NotFoundError("Attendee not found.")
    return dict(row)


def _clean_attendee(data: dict, seminar: dict) -> dict:
    row = {
        "full_name": str(data.get("full_name", "")).strip(),
        "email": str(data.get("email", "")).strip(),
        "attended_minutes": str(data.get("attended_minutes", "")).strip(),
        "affiliation": str(data.get("affiliation", "")).strip(),
    }
    validate_attendee_fields(row, seminar["duration_minutes"])
    from pipeline.clean import smart_title  # local import keeps module load order simple
    return {
        "full_name": smart_title(row["full_name"]),
        "email": row["email"].lower(),
        "attended_minutes": int(row["attended_minutes"]),
        "affiliation": " ".join(row["affiliation"].split())[:120],
    }


def add_attendee(conn, seminar_id: int, data: dict, registered_via: str = "manual") -> int:
    seminar = get_seminar(conn, seminar_id)
    clean = _clean_attendee(data, seminar)
    payment_status = "unpaid" if seminar["fee"] > 0 else "free"
    try:
        cur = conn.execute(
            """INSERT INTO attendees (seminar_id, full_name, email, affiliation, attended_minutes,
                   payment_status, registered_via) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (seminar_id, clean["full_name"], clean["email"], clean["affiliation"],
             clean["attended_minutes"], payment_status, registered_via),
        )
    except IntegrityError as exc:
        raise DuplicateRecordError(f"{clean['email']} is already on this seminar's list.") from exc
    sync_certificate(conn, cur.lastrowid, commit=False)
    conn.commit()
    return cur.lastrowid


def update_attendee(conn, attendee_id: int, data: dict) -> None:
    attendee = get_attendee(conn, attendee_id)
    seminar = get_seminar(conn, attendee["seminar_id"])
    clean = _clean_attendee(data, seminar)
    try:
        conn.execute(
            "UPDATE attendees SET full_name = ?, email = ?, affiliation = ?, attended_minutes = ? WHERE id = ?",
            (clean["full_name"], clean["email"], clean["affiliation"], clean["attended_minutes"], attendee_id),
        )
    except IntegrityError as exc:
        raise DuplicateRecordError(f"{clean['email']} is already on this seminar's list.") from exc
    sync_certificate(conn, attendee_id, commit=False)
    conn.commit()


def delete_attendee(conn, attendee_id: int) -> None:
    get_attendee(conn, attendee_id)
    conn.execute("DELETE FROM attendees WHERE id = ?", (attendee_id,))
    conn.commit()


def upsert_attendee(conn, seminar_id: int, row: dict, seminar_fee: float) -> int:
    """Insert or update by (seminar, email). Used by the pipeline Store stage."""
    payment_status = "unpaid" if seminar_fee > 0 else "free"
    conn.execute(
        """INSERT INTO attendees (seminar_id, full_name, email, affiliation, attended_minutes,
               payment_status, registered_via) VALUES (?, ?, ?, ?, ?, ?, 'csv')
           ON CONFLICT (seminar_id, email) DO UPDATE SET
               full_name = excluded.full_name,
               affiliation = CASE WHEN excluded.affiliation = '' THEN attendees.affiliation
                                  ELSE excluded.affiliation END,
               attended_minutes = excluded.attended_minutes""",
        (seminar_id, row["full_name"], row["email"], row["affiliation"], row["attended_minutes"], payment_status),
    )
    found = conn.execute("SELECT id FROM attendees WHERE seminar_id = ? AND email = ?",
                         (seminar_id, row["email"])).fetchone()
    return found["id"]


def existing_codes(conn) -> set:
    return {row["code"] for row in conn.execute("SELECT code FROM certificates").fetchall()}


def sync_certificate(conn, attendee_id: int, codes: set | None = None, commit: bool = True) -> str | None:
    """Issue, keep or withdraw the attendee's certificate based on the rule.

    Paid seminars only issue a certificate once the fee is paid.
    Returns the certificate code, or None when not eligible.
    """
    row = conn.execute(
        """SELECT a.*, s.duration_minutes, s.min_attendance_pct, s.title, s.event_date, s.fee,
                  c.code AS existing_code
             FROM attendees a JOIN seminars s ON s.id = a.seminar_id
             LEFT JOIN certificates c ON c.attendee_id = a.id
            WHERE a.id = ?""", (attendee_id,)).fetchone()
    if row is None:
        raise NotFoundError("Attendee not found.")
    seminar = Seminar(row["seminar_id"], row["title"], row["event_date"], row["duration_minutes"],
                      row["min_attendance_pct"], fee=row["fee"])
    attendee = Attendee(row["full_name"], row["email"], row["attended_minutes"])
    pct = attendee.attendance_pct(seminar)
    fee_ok = row["payment_status"] in ("free", "paid")
    code = row["existing_code"]

    if attendee.is_eligible(seminar) and fee_ok:
        if code is None:
            code = generate_unique_code(seminar.id, codes if codes is not None else existing_codes(conn))
            conn.execute("INSERT INTO certificates (attendee_id, code, attendance_pct) VALUES (?, ?, ?)",
                         (attendee_id, code, pct))
        else:
            conn.execute("UPDATE certificates SET attendance_pct = ? WHERE attendee_id = ?", (pct, attendee_id))
    else:
        if code is not None:
            conn.execute("DELETE FROM certificates WHERE attendee_id = ?", (attendee_id,))
        code = None
    if commit:
        conn.commit()
    return code


CERTIFICATE_SELECT = """
    SELECT c.id, c.code, c.attendance_pct, c.issued_at,
           a.id AS attendee_id, a.full_name, a.email, a.affiliation, a.attended_minutes,
           s.id AS seminar_id, s.title, s.speaker, s.venue, s.event_date, s.organizer_id,
           u.full_name AS organizer_name, u.organization AS organizer_org,
           t.heading, t.body, t.signatory_name, t.signatory_title, t.accent_color, t.signature_png,
           (SELECT d.status FROM deliveries d WHERE d.certificate_id = c.id
             ORDER BY d.id DESC LIMIT 1) AS delivery_status
      FROM certificates c
      JOIN attendees a ON a.id = c.attendee_id
      JOIN seminars s ON s.id = a.seminar_id
      JOIN users u ON u.id = s.organizer_id
      LEFT JOIN certificate_templates t ON t.seminar_id = s.id
"""


def get_certificate(conn, code: str) -> dict:
    row = conn.execute(CERTIFICATE_SELECT + " WHERE c.code = ?", (code,)).fetchone()
    if row is None:
        raise NotFoundError("No certificate has that code.")
    return dict(row)


def list_certificates(conn, seminar_id: int | None = None, email: str | None = None,
                      organizer_id: int | None = None) -> list[dict]:
    where, params = [], []
    if seminar_id is not None:
        where.append("s.id = ?")
        params.append(seminar_id)
    if email is not None:
        where.append("a.email = ?")
        params.append(email.lower())
    if organizer_id is not None:
        where.append("s.organizer_id = ?")
        params.append(organizer_id)
    sql = CERTIFICATE_SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.issued_at DESC, c.id DESC"
    return _as_dicts(conn.execute(sql, params).fetchall())


def certificate_render_data(cert: dict, base_url: str) -> dict:
    """Values for the PDF template (the mail-merge fields)."""
    organizer = cert["organizer_org"] or cert["organizer_name"]
    return {
        "name": cert["full_name"],
        "seminar": cert["title"],
        "date": pretty_date(cert["event_date"]),
        "venue": cert["venue"] or "online",
        "speaker": cert["speaker"] or "the resource speaker",
        "hours": format_hours(cert["attended_minutes"]),
        "code": cert["code"],
        "organizer": organizer,
        "heading": cert["heading"] or DEFAULT_HEADING,
        "body": cert["body"] or DEFAULT_BODY,
        "signatory_name": cert["signatory_name"],
        "signatory_title": cert["signatory_title"],
        "signature_png": cert.get("signature_png") or "",
        "accent_color": cert["accent_color"] or "#1f4e79",
        "verify_url": f"{base_url.rstrip('/')}/verify/{cert['code']}",
    }


# =========================================================================
# Deliveries (email log and resend list)
# =========================================================================

def record_delivery(conn, certificate_id: int, recipient: str, status: str, provider: str, message: str) -> int:
    attempt = conn.execute("SELECT COUNT(*) FROM deliveries WHERE certificate_id = ?",
                           (certificate_id,)).fetchone()[0] + 1
    cur = conn.execute(
        """INSERT INTO deliveries (certificate_id, recipient, status, provider, message, attempt_no, attempted_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (certificate_id, recipient, status, provider, message[:300], attempt, now_iso()),
    )
    conn.commit()
    return cur.lastrowid


def list_deliveries(conn, seminar_id: int | None = None, status: str | None = None,
                    organizer_id: int | None = None, limit: int = 200) -> list[dict]:
    sql = """SELECT d.*, c.code, a.full_name, a.seminar_id, s.title
               FROM deliveries d JOIN certificates c ON c.id = d.certificate_id
               JOIN attendees a ON a.id = c.attendee_id JOIN seminars s ON s.id = a.seminar_id"""
    where, params = [], []
    if seminar_id is not None:
        where.append("a.seminar_id = ?")
        params.append(seminar_id)
    if status is not None:
        where.append("d.status = ?")
        params.append(status)
    if organizer_id is not None:
        where.append("s.organizer_id = ?")
        params.append(organizer_id)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY d.id DESC LIMIT ?"
    params.append(limit)
    return _as_dicts(conn.execute(sql, params).fetchall())


def resend_list(conn, seminar_id: int) -> list[dict]:
    """Certificates whose latest delivery failed."""
    return [c for c in list_certificates(conn, seminar_id=seminar_id) if c["delivery_status"] == "failed"]


def undelivered(conn, seminar_id: int) -> list[dict]:
    """Certificates that were never emailed (failed ones are on the resend list)."""
    return [c for c in list_certificates(conn, seminar_id=seminar_id) if c["delivery_status"] is None]


# =========================================================================
# Payments
# =========================================================================

def create_payment(conn, attendee_id: int, amount: float, provider: str, external_id: str,
                   invoice_id: str = "", invoice_url: str = "", status: str = "pending") -> int:
    cur = conn.execute(
        """INSERT INTO payments (attendee_id, amount, provider, external_id, invoice_id, invoice_url, status)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (attendee_id, amount, provider, external_id, invoice_id, invoice_url, status),
    )
    conn.commit()
    return cur.lastrowid


def get_payment(conn, external_id: str) -> dict:
    row = conn.execute("SELECT * FROM payments WHERE external_id = ?", (external_id,)).fetchone()
    if row is None:
        raise NotFoundError("Payment not found.")
    return dict(row)


def mark_payment(conn, external_id: str, status: str, method: str = "", reference: str = "") -> dict:
    payment = get_payment(conn, external_id)
    if payment["status"] == "paid":
        return payment  # webhooks can arrive twice; paying twice must not happen
    paid_at = now_iso() if status == "paid" else None
    conn.execute("UPDATE payments SET status = ?, method = ?, reference = ?, paid_at = ? WHERE external_id = ?",
                 (status, method, reference, paid_at, external_id))
    if status == "paid":
        conn.execute("UPDATE attendees SET payment_status = 'paid' WHERE id = ?", (payment["attendee_id"],))
        sync_certificate(conn, payment["attendee_id"], commit=False)
    conn.commit()
    return get_payment(conn, external_id)


def list_payments(conn, email: str | None = None, organizer_id: int | None = None) -> list[dict]:
    sql = """SELECT p.*, a.full_name, a.email, s.title, s.id AS seminar_id
               FROM payments p JOIN attendees a ON a.id = p.attendee_id
               JOIN seminars s ON s.id = a.seminar_id"""
    params = []
    if email is not None:
        sql += " WHERE a.email = ?"
        params.append(email.lower())
    elif organizer_id is not None:
        sql += " WHERE s.organizer_id = ?"
        params.append(organizer_id)
    sql += " ORDER BY p.id DESC"
    return _as_dicts(conn.execute(sql, params).fetchall())


# =========================================================================
# Participant view
# =========================================================================

def registrations_for(conn, email: str) -> list[dict]:
    rows = conn.execute(
        """SELECT a.*, s.title, s.event_date, s.fee, s.duration_minutes, s.min_attendance_pct,
                  c.code, c.attendance_pct, c.issued_at,
                  (SELECT p.status FROM payments p WHERE p.attendee_id = a.id
                    ORDER BY p.id DESC LIMIT 1) AS last_payment_status
             FROM attendees a
             JOIN seminars s ON s.id = a.seminar_id
             LEFT JOIN certificates c ON c.attendee_id = a.id
            WHERE a.email = ? ORDER BY s.event_date DESC""",
        (email.lower(),),
    ).fetchall()
    return _as_dicts(rows)


# =========================================================================
# Pipeline runs
# =========================================================================

def save_run(conn, seminar_id, source_file, status, records_in, records_out, rejected_rows,
             stage_results, triggered_by, started_at, finished_at) -> int:
    cur = conn.execute(
        """INSERT INTO pipeline_runs (seminar_id, source_file, status, records_in, records_out, rejected,
               stages_json, triggered_by, started_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (seminar_id, source_file, status, records_in, records_out, len(rejected_rows),
         json.dumps(stage_results), triggered_by, started_at, finished_at),
    )
    run_id = cur.lastrowid
    conn.executemany(
        "INSERT INTO rejected_rows (run_id, row_number, stage, reason, raw_json) VALUES (?, ?, ?, ?, ?)",
        [(run_id, r["row_number"], r["stage"], r["reason"], json.dumps(r["raw"])) for r in rejected_rows],
    )
    conn.commit()
    return run_id


def _run_dict(row) -> dict:
    data = dict(row)
    data["stages"] = json.loads(data.pop("stages_json") or "[]")
    return data


def list_runs(conn, seminar_id: int | None = None, organizer_id: int | None = None, limit: int = 50) -> list[dict]:
    sql = """SELECT r.*, s.title FROM pipeline_runs r LEFT JOIN seminars s ON s.id = r.seminar_id"""
    where, params = [], []
    if seminar_id is not None:
        where.append("r.seminar_id = ?")
        params.append(seminar_id)
    if organizer_id is not None:
        where.append("s.organizer_id = ?")
        params.append(organizer_id)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY r.id DESC LIMIT ?"
    params.append(limit)
    return [_run_dict(row) for row in conn.execute(sql, params).fetchall()]


def get_run(conn, run_id: int) -> dict:
    row = conn.execute("""SELECT r.*, s.title, s.organizer_id FROM pipeline_runs r
                          LEFT JOIN seminars s ON s.id = r.seminar_id WHERE r.id = ?""", (run_id,)).fetchone()
    if row is None:
        raise NotFoundError("Pipeline run not found.")
    data = _run_dict(row)
    rejected = conn.execute("SELECT * FROM rejected_rows WHERE run_id = ? ORDER BY row_number", (run_id,)).fetchall()
    data["rejected_rows"] = [{**dict(r), "raw": json.loads(r["raw_json"])} for r in rejected]
    for item in data["rejected_rows"]:
        item.pop("raw_json", None)
    return data
