"""HTML pages: sign-up, sign-in, CSRF, the organizer workflow and verification."""
import io
import unittest
from unittest import mock

from services import repository
from tests.helpers import CSV_TEXT, ORGANIZER, PARTICIPANT, AppTestCase


class TestHealthCheck(AppTestCase):
    def test_healthz_reports_database_ok(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok", "database": "ok"})

    def test_healthz_returns_503_when_database_is_down(self):
        broken = mock.Mock()
        broken.execute.side_effect = RuntimeError("connection refused")
        with mock.patch("web.pages.get_db", return_value=broken):
            response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["database"], "unavailable")


class TestPublicPages(AppTestCase):
    def test_public_pages_load(self):
        for url in ("/", "/seminars", "/verify", "/pipeline", "/compare", "/login", "/register",
                    "/architecture", "/healthz", f"/seminars/{self.seminar_id}"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_unknown_page_404_and_protected_page_redirects(self):
        self.assertEqual(self.client.get("/seminars/999").status_code, 404)
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_verify_messages(self):
        self.assertIn(b"does not look like", self.client.get("/verify/abc").data)
        self.assertEqual(self.client.get("/verify/CERT-0001-AAAAAA-00").status_code, 400)


class TestAuthPages(AppTestCase):
    def test_register_then_dashboard(self):
        token = self.csrf()
        response = self.client.post("/register", data={
            "full_name": "New Organizer", "email": "neworg@x.co", "password": "longenough",
            "confirm_password": "longenough", "role": "organizer", "csrf_token": token})
        self.assertEqual(response.status_code, 302)
        self.assertIn(b"Your seminars", self.client.get("/dashboard").data)

    def test_register_shows_validation_messages(self):
        token = self.csrf()
        response = self.client.post("/register", data={
            "full_name": "X", "email": "neworg@x.co", "password": "longenough",
            "confirm_password": "longenough", "role": "organizer", "csrf_token": token})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Full name must be 2 to 100 characters", response.data)
        mismatch = self.client.post("/register", data={"full_name": "Good Name", "email": "a@b.co",
                                                       "password": "longenough", "confirm_password": "different",
                                                       "role": "participant", "csrf_token": token})
        self.assertIn(b"Passwords do not match", mismatch.data)

    def test_login_wrong_password_and_missing_csrf(self):
        token = self.csrf()
        bad = self.client.post("/login", data={"email": ORGANIZER["email"], "password": "nope", "csrf_token": token})
        self.assertEqual(bad.status_code, 401)
        no_token = self.client.post("/login", data={"email": ORGANIZER["email"], "password": ORGANIZER["password"]})
        self.assertEqual(no_token.status_code, 400)

    def test_open_redirect_blocked(self):
        token = self.csrf()
        response = self.client.post("/login?next=//evil.example", data={
            "email": ORGANIZER["email"], "password": ORGANIZER["password"], "csrf_token": token})
        self.assertEqual(response.headers["Location"], "/dashboard")


class TestOrganizerWorkflow(AppTestCase):
    def setUp(self):
        super().setUp()
        self.form_login()
        with self.client.session_transaction() as sess:
            self.token = sess["csrf_token"]

    def post(self, url, **data):
        return self.client.post(url, data={"csrf_token": self.token, **data})

    def test_import_send_resend_download(self):
        upload = self.client.post(f"/seminars/{self.seminar_id}/import", data={
            "csrf_token": self.token, "csv_file": (io.BytesIO(CSV_TEXT.encode()), "attendance.csv")},
            content_type="multipart/form-data")
        self.assertEqual(upload.status_code, 302)
        self.assertIn("/pipeline?run=", upload.headers["Location"])
        page = self.client.get(upload.headers["Location"]).data
        self.assertIn(b"Rejected rows", page)
        self.assertIn(b"is not a valid email address", page)

        self.post(f"/seminars/{self.seminar_id}/send", mode="all")
        resend = repository.resend_list(self.conn, self.seminar_id)
        self.assertEqual(len(resend), 1)

        # fix the email, then resend that one certificate
        self.post(f"/attendees/{resend[0]['attendee_id']}/edit", full_name="Fail Mail", email="fixed@example.com",
                  attended_minutes="100", affiliation="")
        self.post(f"/certificates/{resend[0]['code']}/resend")
        self.assertEqual(repository.resend_list(self.conn, self.seminar_id), [])

        zipped = self.client.get(f"/seminars/{self.seminar_id}/certificates.zip")
        self.assertEqual(zipped.mimetype, "application/zip")
        code = repository.list_certificates(self.conn, seminar_id=self.seminar_id)[0]["code"]
        pdf = self.client.get(f"/certificates/{code}.pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        self.assertIn(b"Valid certificate", self.client.get(f"/verify/{code}").data)

    def test_wrong_file_type_rejected(self):
        response = self.client.post(f"/seminars/{self.seminar_id}/import", data={
            "csrf_token": self.token, "csv_file": (io.BytesIO(b"x"), "photo.png")}, content_type="multipart/form-data",
            follow_redirects=True)
        self.assertIn(b"Only .csv files", response.data)

    def test_create_edit_delete_seminar_and_template(self):
        created = self.post("/seminars/new", title="Brand New", event_date="2026-12-20", duration_minutes="60",
                            min_attendance_pct="80", fee="0")
        self.assertEqual(created.status_code, 302)
        new_id = int(created.headers["Location"].rsplit("/", 1)[1])
        invalid = self.post(f"/seminars/{new_id}/edit", title="Brand New", event_date="not a date",
                            duration_minutes="60", min_attendance_pct="80", fee="0")
        self.assertEqual(invalid.status_code, 400)
        self.assertIn(b"real date", invalid.data)
        bad_template = self.post(f"/seminars/{new_id}/template", heading="Cert", body="Hi {nmae}", accent_color="#000000")
        self.assertIn(b"Unknown placeholder", bad_template.data)
        self.assertEqual(self.client.get(f"/seminars/{new_id}/template/preview.pdf").mimetype, "application/pdf")
        self.assertEqual(self.post(f"/seminars/{new_id}/delete").status_code, 302)
        self.assertEqual(self.client.get(f"/seminars/{new_id}").status_code, 404)

    def test_participant_cannot_open_management_or_others_pdf(self):
        self.post(f"/seminars/{self.seminar_id}/attendees", full_name="Ben Cruz", email="ben@example.com",
                  attended_minutes="100")
        code = repository.list_certificates(self.conn, seminar_id=self.seminar_id)[0]["code"]
        self.client.post("/logout", data={"csrf_token": self.token})
        self.form_login(PARTICIPANT)
        self.assertEqual(self.client.get(f"/seminars/{self.seminar_id}/edit").status_code, 403)
        self.assertEqual(self.client.get(f"/certificates/{code}.pdf").status_code, 403)


class TestParticipantFlow(AppTestCase):
    def test_join_and_pay_redirects_to_hitpay(self):
        self.app.config.update(HITPAY_API_KEY="sandbox-key")
        repository.update_seminar(self.conn, self.seminar_id, {
            "title": "Paid", "event_date": "2026-12-20", "duration_minutes": "60", "fee": "150"})
        self.form_login(PARTICIPANT)
        with self.client.session_transaction() as sess:
            token = sess["csrf_token"]
        self.client.post(f"/seminars/{self.seminar_id}/join", data={"csrf_token": token})
        attendee = repository.registrations_for(self.conn, PARTICIPANT["email"])[0]
        self.assertEqual(attendee["payment_status"], "unpaid")
        fake_invoice = {"invoice_id": "req1", "invoice_url": "https://securecheckout.sandbox.hit-pay.com/req1", "status": "pending"}
        with mock.patch("services.payment_service.HitPayGateway.create_checkout", return_value=fake_invoice) as create:
            response = self.client.post(f"/registrations/{attendee['id']}/pay", data={"csrf_token": token})
        self.assertEqual(response.headers["Location"], fake_invoice["invoice_url"])
        self.assertEqual(create.call_args.args[1], 150.0)   # amount from the database
        external_id = repository.list_payments(self.conn, email=PARTICIPANT["email"])[0]["external_id"]
        with mock.patch("services.payment_service.HitPayGateway.get_status",
                        return_value={"status": "completed", "method": "CARD", "reference": "pay1"}):
            self.client.get(f"/payments/return?external_id={external_id}")
        self.assertEqual(repository.get_payment(self.conn, external_id)["status"], "paid")


if __name__ == "__main__":
    unittest.main()
