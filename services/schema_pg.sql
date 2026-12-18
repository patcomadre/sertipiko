-- Sertipiko database schema (PostgreSQL). Same tables as schema.sql.

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    full_name     TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('organizer', 'participant')),
    organization  TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL DEFAULT (to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE TABLE IF NOT EXISTS seminars (
    id                 SERIAL PRIMARY KEY,
    organizer_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title              TEXT    NOT NULL,
    speaker            TEXT    NOT NULL DEFAULT '',
    venue              TEXT    NOT NULL DEFAULT '',
    event_date         TEXT    NOT NULL,
    duration_minutes   INTEGER NOT NULL CHECK (duration_minutes > 0),
    min_attendance_pct INTEGER NOT NULL DEFAULT 80 CHECK (min_attendance_pct BETWEEN 1 AND 100),
    fee                DOUBLE PRECISION    NOT NULL DEFAULT 0 CHECK (fee >= 0),
    created_at         TEXT    NOT NULL DEFAULT (to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE TABLE IF NOT EXISTS certificate_templates (
    id              SERIAL PRIMARY KEY,
    seminar_id      INTEGER NOT NULL UNIQUE REFERENCES seminars(id) ON DELETE CASCADE,
    heading         TEXT    NOT NULL,
    body            TEXT    NOT NULL,
    signatory_name  TEXT    NOT NULL DEFAULT '',
    signatory_title TEXT    NOT NULL DEFAULT '',
    accent_color    TEXT    NOT NULL DEFAULT '#1f4e79',
    signature_png   TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS attendees (
    id               SERIAL PRIMARY KEY,
    seminar_id       INTEGER NOT NULL REFERENCES seminars(id) ON DELETE CASCADE,
    full_name        TEXT    NOT NULL,
    email            TEXT    NOT NULL,
    affiliation      TEXT    NOT NULL DEFAULT '',
    attended_minutes INTEGER NOT NULL DEFAULT 0 CHECK (attended_minutes >= 0),
    payment_status   TEXT    NOT NULL DEFAULT 'free' CHECK (payment_status IN ('free', 'unpaid', 'paid')),
    registered_via   TEXT    NOT NULL DEFAULT 'csv' CHECK (registered_via IN ('csv', 'online', 'manual')),
    created_at       TEXT    NOT NULL DEFAULT (to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')),
    UNIQUE (seminar_id, email)
);

CREATE TABLE IF NOT EXISTS certificates (
    id             SERIAL PRIMARY KEY,
    attendee_id    INTEGER NOT NULL UNIQUE REFERENCES attendees(id) ON DELETE CASCADE,
    code           TEXT    NOT NULL UNIQUE,
    attendance_pct DOUBLE PRECISION    NOT NULL,
    issued_at      TEXT    NOT NULL DEFAULT (to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE TABLE IF NOT EXISTS deliveries (
    id             SERIAL PRIMARY KEY,
    certificate_id INTEGER NOT NULL REFERENCES certificates(id) ON DELETE CASCADE,
    recipient      TEXT    NOT NULL,
    status         TEXT    NOT NULL CHECK (status IN ('sent', 'simulated', 'failed')),
    provider       TEXT    NOT NULL,
    message        TEXT    NOT NULL DEFAULT '',
    attempt_no     INTEGER NOT NULL DEFAULT 1,
    attempted_at   TEXT    NOT NULL DEFAULT (to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE TABLE IF NOT EXISTS payments (
    id          SERIAL PRIMARY KEY,
    attendee_id INTEGER NOT NULL REFERENCES attendees(id) ON DELETE CASCADE,
    amount      DOUBLE PRECISION    NOT NULL CHECK (amount > 0),
    provider    TEXT    NOT NULL,
    external_id TEXT    NOT NULL UNIQUE,
    invoice_id  TEXT    NOT NULL DEFAULT '',
    invoice_url TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'expired', 'failed')),
    method      TEXT    NOT NULL DEFAULT '',
    reference   TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL DEFAULT (to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')),
    paid_at     TEXT
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id           SERIAL PRIMARY KEY,
    seminar_id   INTEGER REFERENCES seminars(id) ON DELETE SET NULL,
    source_file  TEXT    NOT NULL,
    status       TEXT    NOT NULL CHECK (status IN ('done', 'failed')),
    records_in   INTEGER NOT NULL DEFAULT 0,
    records_out  INTEGER NOT NULL DEFAULT 0,
    rejected     INTEGER NOT NULL DEFAULT 0,
    stages_json  TEXT    NOT NULL DEFAULT '[]',
    triggered_by TEXT    NOT NULL DEFAULT 'cli',
    started_at   TEXT    NOT NULL,
    finished_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS rejected_rows (
    id         SERIAL PRIMARY KEY,
    run_id     INTEGER NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    row_number INTEGER NOT NULL,
    stage      TEXT    NOT NULL,
    reason     TEXT    NOT NULL,
    raw_json   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attendees_email ON attendees(email);
CREATE INDEX IF NOT EXISTS idx_deliveries_cert ON deliveries(certificate_id);
