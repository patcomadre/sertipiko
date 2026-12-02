"""Database rules: validation, duplicates, certificate issuing, payments, deliveries."""
import unittest

from errors import DuplicateRecordError, NotFoundError, TemplateError, ValidationError
from services import certificate_service, repository
from services.email_service import SimulatedEmailSender
from tests.helpers import ORGANIZER, SEMINAR, DbTestCase


class TestUsersAndSeminars(DbTestCase):
    def test_duplicate_email_rejected(self):
        with self.assertRaises(DuplicateRecordError):
            repository.create_user(self.conn, {**ORGANIZER, "email": ORGANIZER["email"].upper()})

    def test_user_validation(self):
        for bad in ({"full_name": "A"}, {"email": "nope"}, {"role": "admin"}, {"password": "short"}):
            with self.assertRaises(ValidationError):
                repository.create_user(self.conn, {**ORGANIZER, "email": "new@x.co", **bad})

    def test_sql_injection_is_just_text(self):
        user_id = repository.create_user(self.conn, {**ORGANIZER, "email": "inj@x.co",
                                                     "full_name": "Robert'); DROP TABLE users;--"})
        self.assertEqual(repository.get_user(self.conn, user_id).full_name, "Robert'); DROP TABLE users;--")
        self.assertEqual(repository.count_users_by_role(self.conn)["organizer"], 3)

    def test_seminar_validation(self):
        cases = {"title": "ab", "event_date": "2026-02-30", "duration_minutes": "0",
                 "min_attendance_pct": "101", "fee": "-1"}
        for field, value in cases.items():
            with self.assertRaises(ValidationError) as caught:
                repository.create_seminar(self.conn, self.organizer_id, {**SEMINAR, field: value})
            self.assertEqual(caught.exception.field, field)
        with self.assertRaises(ValidationError):
            repository.create_seminar(self.conn, self.organizer_id, {**SEMINAR, "fee": "5"})

    def test_new_seminar_gets_default_template(self):
        self.assertIn("{name}", repository.get_template(self.conn, self.seminar_id)["body"])

    def test_template_validation(self):
        with self.assertRaises(TemplateError):
            repository.save_template(self.conn, self.seminar_id, {"heading": "Cert", "body": "{nmae}"})
        with self.assertRaises(ValidationError):
            repository.save_template(self.conn, self.seminar_id, {"heading": "Cert", "body": "{name}",
                                                                  "accent_color": "blue"})

    def test_missing_records(self):
        for call in (lambda: repository.get_seminar(self.conn, 999), lambda: repository.get_attendee(self.conn, 999),
                     lambda: repository.get_certificate(self.conn, "CERT-x"), lambda: repository.get_run(self.conn, 9)):
            with self.assertRaises(NotFoundError):
                call()


class TestAttendeesAndCertificates(DbTestCase):
    def add(self, email="ana@example.com", minutes="100"):
        return repository.add_attendee(self.conn, self.seminar_id,
                                       {"full_name": "ana reyes", "email": email, "attended_minutes": minutes})

    def test_add_issues_certificate_when_eligible(self):
        attendee = repository.get_attendee(self.conn, self.add())
        self.assertEqual(attendee["full_name"], "Ana Reyes")
        self.assertIsNotNone(attendee["code"])

    def test_duplicate_attendee(self):
        self.add()
        with self.assertRaises(DuplicateRecordError):
            self.add(email="ANA@example.com")

    def test_update_below_rule_withdraws_certificate(self):
        attendee_id = self.add()
        repository.update_attendee(self.conn, attendee_id, {"full_name": "Ana Reyes", "email": "ana@example.com",
                                                            "attended_minutes": "10"})
        self.assertIsNone(repository.get_attendee(self.conn, attendee_id)["code"])

    def test_changing_seminar_rule_rechecks_certificates(self):
        attendee_id = self.add(minutes="85")
        repository.update_seminar(self.conn, self.seminar_id, {**SEMINAR, "min_attendance_pct": "90"})
        self.assertIsNone(repository.get_attendee(self.conn, attendee_id)["code"])

    def test_paid_seminar_waits_for_payment(self):
        repository.update_seminar(self.conn, self.seminar_id, {**SEMINAR, "fee": "200"})
        attendee_id = self.add()
        self.assertIsNone(repository.get_attendee(self.conn, attendee_id)["code"])
        repository.create_payment(self.conn, attendee_id, 200, "hitpay", "SRT-1", "inv1")
        repository.mark_payment(self.conn, "SRT-1", "paid", "GCASH", "inv1")
        self.assertIsNotNone(repository.get_attendee(self.conn, attendee_id)["code"])
        # a second webhook for the same payment changes nothing
        again = repository.mark_payment(self.conn, "SRT-1", "failed")
        self.assertEqual(again["status"], "paid")

    def test_delivery_log_and_resend_list(self):
        self.add()
        self.add(email="bounce@mail.invalid")
        certs = repository.undelivered(self.conn, self.seminar_id)
        summary = certificate_service.deliver(self.conn, certs, SimulatedEmailSender(None), "http://t", str(self.tmp),
                                              attach=False)
        self.assertEqual((summary["simulated"], summary["failed"]), (1, 1))
        self.assertEqual([c["email"] for c in repository.resend_list(self.conn, self.seminar_id)], ["bounce@mail.invalid"])
        self.assertEqual(repository.undelivered(self.conn, self.seminar_id), [])
        self.assertEqual(len(repository.list_deliveries(self.conn, status="failed")), 1)

    def test_zip_contains_every_certificate(self):
        import io
        import zipfile
        self.add()
        self.add(email="ben@example.com")
        data = certificate_service.build_zip(repository.list_certificates(self.conn, seminar_id=self.seminar_id),
                                             "http://t", str(self.tmp / "certs"))
        self.assertEqual(len(zipfile.ZipFile(io.BytesIO(data)).namelist()), 2)


if __name__ == "__main__":
    unittest.main()
