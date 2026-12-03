"""Shared test setup: a fresh temporary database and a fake QR image."""
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app import create_app
from services import database, repository

ORGANIZER = {"full_name": "Olivia Organizer", "email": "olivia@sertipiko.test", "password": "Organizer#2026",
             "role": "organizer", "organization": "PSU Test Society"}
OTHER_ORGANIZER = {"full_name": "Oscar Other", "email": "oscar@sertipiko.test", "password": "Organizer#2026",
                   "role": "organizer", "organization": "Other Org"}
PARTICIPANT = {"full_name": "Paula Participant", "email": "paula@sertipiko.test", "password": "Participant#2026",
               "role": "participant", "organization": "PSU Urdaneta"}
SEMINAR = {"title": "Testing Seminar", "speaker": "Dr. Test", "venue": "Room 1", "event_date": "2026-11-20",
           "duration_minutes": "100", "min_attendance_pct": "80", "fee": "0"}

CSV_TEXT = (
    "Full Name,Email,Attended Minutes,Affiliation\n"
    "Paula Participant,paula@sertipiko.test,100,PSU\n"       # eligible (100%)
    "  ana   REYES ,Ana.Reyes@Example.com,80,\n"             # eligible at exactly 80%
    "Ben Cruz,ben@example.com,79,\n"                          # one minute short
    ",blank@example.com,50,\n"                                # missing name
    "Carl Bad,carl@example,50,\n"                             # bad email
    "Dina Neg,dina@example.com,-5,\n"                         # negative
    "Paula Again,PAULA@sertipiko.test,90,\n"                  # duplicate email
    "Fail Mail,fail@mail.invalid,100,\n"                      # eligible, email bounces
)


def fake_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


FAKE_PNG = fake_png()


class DbTestCase(unittest.TestCase):
    """A temporary SQLite file per test with two organizers, one participant and a seminar."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        # Set TEST_DATABASE_URL=postgresql://... to run every test on PostgreSQL;
        # by default each test gets its own temporary SQLite file.
        self.db_target = os.getenv("TEST_DATABASE_URL") or str(self.tmp / "test.db")
        self.conn = database.connect(self.db_target)
        if database.is_postgres(self.conn):
            self.conn.executescript("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
            self.conn.commit()
        database.init_db(self.conn)
        self.organizer_id = repository.create_user(self.conn, ORGANIZER)
        self.other_id = repository.create_user(self.conn, OTHER_ORGANIZER)
        self.participant_id = repository.create_user(self.conn, PARTICIPANT)
        self.seminar_id = repository.create_seminar(self.conn, self.organizer_id, SEMINAR)
        self.qr_patch = mock.patch("services.qr_service.get_qr_png", return_value=FAKE_PNG)
        self.qr_patch.start()

    def tearDown(self):
        self.qr_patch.stop()
        self.conn.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class AppTestCase(DbTestCase):
    """DbTestCase plus a Flask test client on the same database."""

    def setUp(self):
        super().setUp()
        self.app = create_app({
            "TESTING": True, "DATABASE": self.db_target, "AUTO_SEED": False,
            "CERT_OUTPUT_DIR": str(self.tmp / "certs"), "APP_BASE_URL": "http://test.local",
            "EMAIL_API_KEY": "", "HITPAY_API_KEY": "", "HITPAY_WEBHOOK_SALT": "",
        })
        self.client = self.app.test_client()
        self.outbox_patch = mock.patch("services.email_service.OUTBOX_DIR", self.tmp / "outbox")
        self.outbox_patch.start()

    def tearDown(self):
        self.outbox_patch.stop()
        super().tearDown()

    def api_login(self, who=ORGANIZER):
        response = self.client.post("/api/auth/login", json={"email": who["email"], "password": who["password"]})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response

    def csrf(self) -> str:
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            return sess["csrf_token"]

    def form_login(self, who=ORGANIZER):
        token = self.csrf()
        return self.client.post("/login", data={"email": who["email"], "password": who["password"],
                                                "csrf_token": token})
