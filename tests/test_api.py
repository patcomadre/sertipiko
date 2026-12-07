"""REST API endpoints through Flask's test client: status codes and JSON."""
import hashlib
import hmac
import json
import unittest
from unittest import mock

from services import repository
from tests.helpers import CSV_TEXT, OTHER_ORGANIZER, PARTICIPANT, SEMINAR, AppTestCase


class TestAuthApi(AppTestCase):
    def test_login_logout_and_me(self):
        self.assertEqual(self.client.get("/api/me").status_code, 401)
        self.api_login()
        self.assertEqual(self.client.get("/api/me").get_json()["user"]["role"], "organizer")
        self.assertEqual(self.client.post("/api/auth/logout", json={}).status_code, 204)
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_wrong_password(self):
        response = self.client.post("/api/auth/login", json={"email": PARTICIPANT["email"], "password": "nope"})
        self.assertEqual(response.status_code, 401)
        self.assertIn("error", response.get_json())

    def test_register_validation_and_conflict(self):
        good = {"full_name": "New Person", "email": "new@x.co", "password": "longenough", "role": "participant"}
        self.assertEqual(self.client.post("/api/users", json=good).status_code, 201)
        self.assertEqual(self.client.post("/api/users", json=good).status_code, 409)
        bad = self.client.post("/api/users", json={**good, "email": "bad"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.get_json()["field"], "email")
        self.assertEqual(self.client.post("/api/users", data="x", content_type="text/plain").status_code, 400)


class TestStatsApi(AppTestCase):
    def test_stats_counts_roles_and_tables(self):
        response = self.client.get("/api/stats")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(set(data["users_per_role"]), {"organizer", "participant"})
        self.assertGreaterEqual(data["users_per_role"]["organizer"], 1)
        self.assertIn("seminars", data["records_per_table"])
        self.assertNotIn("email", json.dumps(data))   # counts only, no personal data


class TestSeminarApi(AppTestCase):
    def test_public_list_and_get(self):
        data = self.client.get("/api/seminars").get_json()
        self.assertEqual(data["count"], 1)
        self.assertNotIn("organizer_id", data["seminars"][0])
        self.assertEqual(self.client.get(f"/api/seminars/{self.seminar_id}").status_code, 200)
        self.assertEqual(self.client.get("/api/seminars/999").get_json(), {"error": "Seminar not found."})

    def test_crud_as_owner(self):
        self.api_login()
        created = self.client.post("/api/seminars", json={**SEMINAR, "title": "Created by API"})
        self.assertEqual(created.status_code, 201)
        new_id = created.get_json()["seminar"]["id"]
        updated = self.client.put(f"/api/seminars/{new_id}", json={**SEMINAR, "title": "Renamed"})
        self.assertEqual(updated.get_json()["seminar"]["title"], "Renamed")
        self.assertEqual(self.client.put(f"/api/seminars/{new_id}", json={**SEMINAR, "duration_minutes": "x"}).status_code, 400)
        self.assertEqual(self.client.delete(f"/api/seminars/{new_id}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/seminars/{new_id}").status_code, 404)

    def test_permissions(self):
        self.assertEqual(self.client.post("/api/seminars", json=SEMINAR).status_code, 401)
        self.api_login(PARTICIPANT)
        self.assertEqual(self.client.post("/api/seminars", json=SEMINAR).status_code, 403)
        self.client.post("/api/auth/logout", json={})
        self.api_login(OTHER_ORGANIZER)
        self.assertEqual(self.client.delete(f"/api/seminars/{self.seminar_id}").status_code, 403)
        self.assertEqual(self.client.get(f"/api/seminars/{self.seminar_id}/attendees").status_code, 403)

    def test_form_post_without_json_or_token_is_blocked(self):
        self.api_login()
        response = self.client.post("/api/seminars", data=SEMINAR)
        self.assertEqual(response.status_code, 400)

    def test_template_get_and_put(self):
        self.api_login()
        url = f"/api/seminars/{self.seminar_id}/template"
        self.assertEqual(self.client.get(url).status_code, 200)
        ok = self.client.put(url, json={"heading": "Certificate", "body": "Thanks {name}!", "accent_color": "#123456"})
        self.assertEqual(ok.get_json()["template"]["body"], "Thanks {name}!")
        bad = self.client.put(url, json={"heading": "Certificate", "body": "Thanks {nmae}!"})
        self.assertEqual(bad.status_code, 400)


class TestAttendeeAndCertificateApi(AppTestCase):
    def setUp(self):
        super().setUp()
        self.api_login()

    def test_attendee_crud(self):
        url = f"/api/seminars/{self.seminar_id}/attendees"
        body = {"full_name": "Ana Reyes", "email": "ana@example.com", "attended_minutes": 90}
        created = self.client.post(url, json=body)
        self.assertEqual(created.status_code, 201)
        attendee = created.get_json()["attendee"]
        self.assertTrue(attendee["code"].startswith("CERT-"))
        self.assertEqual(self.client.post(url, json=body).status_code, 409)
        self.assertEqual(self.client.post(url, json={**body, "email": "x@y.co", "attended_minutes": 101}).status_code, 400)
        put = self.client.put(f"/api/attendees/{attendee['id']}", json={**body, "attended_minutes": 5})
        self.assertIsNone(put.get_json()["attendee"]["code"])
        self.assertEqual(self.client.delete(f"/api/attendees/{attendee['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/attendees/{attendee['id']}").status_code, 404)

    def test_pipeline_run_then_verify_and_deliver(self):
        run = self.client.post("/api/pipeline/runs", json={"seminar_id": self.seminar_id, "csv_text": CSV_TEXT})
        self.assertEqual(run.status_code, 201)
        self.assertEqual(run.get_json()["run"]["rejected"], 4)
        self.assertEqual(self.client.get("/api/pipeline/runs").get_json()["count"], 1)

        certs = self.client.get(f"/api/certificates?seminar_id={self.seminar_id}").get_json()
        self.assertEqual(certs["count"], 3)
        code = certs["certificates"][0]["code"]

        self.client.post("/api/auth/logout", json={})
        verified = self.client.get(f"/api/certificates/{code}")   # public
        self.assertEqual(verified.status_code, 200)
        self.assertNotIn("email", verified.get_json()["certificate"])
        self.assertEqual(self.client.get("/api/certificates/CERT-0001-AAAAAA-00").status_code, 400)  # bad checksum
        self.assertEqual(self.client.get("/api/certificates/nonsense").status_code, 400)

        self.api_login()
        sent = self.client.post(f"/api/seminars/{self.seminar_id}/deliveries", json={"mode": "all"}).get_json()
        self.assertEqual((sent["simulated"], sent["failed"]), (2, 1))
        failed = self.client.get("/api/deliveries?status=failed").get_json()
        self.assertEqual(failed["count"], 1)
        self.assertEqual(self.client.get("/api/deliveries?status=nope").status_code, 400)
        self.assertEqual(self.client.post(f"/api/seminars/{self.seminar_id}/deliveries", json={"mode": "x"}).status_code, 400)

    def test_resend_list(self):
        url = f"/api/seminars/{self.seminar_id}/resend-list"
        self.assertEqual(self.client.get(url).get_json()["count"], 0)      # nothing sent yet
        self.client.post("/api/pipeline/runs", json={"seminar_id": self.seminar_id, "csv_text": CSV_TEXT})
        self.client.post(f"/api/seminars/{self.seminar_id}/deliveries", json={"mode": "all"})
        data = self.client.get(url).get_json()
        self.assertEqual(data["count"], 1)                                  # the .invalid address failed
        self.assertTrue(data["resend_list"][0]["email"].endswith(".invalid"))
        self.assertTrue(data["resend_list"][0]["code"].startswith("CERT-"))
        self.assertEqual(self.client.get("/api/seminars/999/resend-list").status_code, 404)
        self.api_login(OTHER_ORGANIZER)
        self.assertEqual(self.client.get(url).status_code, 403)             # not their seminar
        self.client.post("/api/auth/logout", json={})
        self.assertEqual(self.client.get(url).status_code, 401)             # signed out

    def test_pipeline_bad_input(self):
        self.assertEqual(self.client.post("/api/pipeline/runs", json={"seminar_id": "x", "csv_text": "a"}).status_code, 400)
        self.assertEqual(self.client.post("/api/pipeline/runs", json={"seminar_id": self.seminar_id}).status_code, 400)
        failed = self.client.post("/api/pipeline/runs", json={"seminar_id": self.seminar_id, "csv_text": "a,b\n1,2"})
        self.assertEqual(failed.status_code, 422)

    def test_participant_sees_only_own_certificates(self):
        self.client.post("/api/pipeline/runs", json={"seminar_id": self.seminar_id, "csv_text": CSV_TEXT})
        self.client.post("/api/auth/logout", json={})
        self.api_login(PARTICIPANT)
        mine = self.client.get("/api/certificates").get_json()
        self.assertEqual(mine["count"], 1)
        self.assertEqual(mine["certificates"][0]["email"], PARTICIPANT["email"])


class TestPaymentApi(AppTestCase):
    def test_status_when_off(self):
        data = self.client.get("/api/payments/status").get_json()
        self.assertFalse(data["enabled"])

    def post_webhook(self, payload: dict, salt="salt"):
        body = json.dumps(payload).encode()
        signature = hmac.new(salt.encode(), body, hashlib.sha256).hexdigest()
        return self.client.post("/api/payments/hitpay/webhook", data=body, content_type="application/json",
                                headers={"Hitpay-Signature": signature})

    def test_webhook_rejects_bad_signature(self):
        self.app.config.update(HITPAY_API_KEY="k", HITPAY_WEBHOOK_SALT="salt")
        self.assertEqual(self.post_webhook({"reference_number": "x"}, salt="wrong").status_code, 401)

    def test_webhook_marks_paid_only_after_hitpay_confirms(self):
        self.app.config.update(HITPAY_API_KEY="k", HITPAY_WEBHOOK_SALT="salt")
        repository.update_seminar(self.conn, self.seminar_id, {**SEMINAR, "fee": "100"})
        attendee_id = repository.add_attendee(self.conn, self.seminar_id, {
            "full_name": "Paula Participant", "email": PARTICIPANT["email"], "attended_minutes": "100"})
        repository.create_payment(self.conn, attendee_id, 100, "hitpay", "SRT-9", "req9")
        with mock.patch("services.payment_service.HitPayGateway.get_status",
                        return_value={"status": "pending", "method": "", "reference": "req9"}):
            pending = self.post_webhook({"id": "req9", "reference_number": "SRT-9", "status": "completed"})
        self.assertEqual(pending.get_json()["status"], "pending")   # body said completed, HitPay said no
        with mock.patch("services.payment_service.HitPayGateway.get_status",
                        return_value={"status": "completed", "method": "CARD", "reference": "pay9"}):
            paid = self.post_webhook({"id": "req9", "reference_number": "SRT-9"})
        self.assertEqual(paid.get_json()["status"], "paid")
        self.assertIsNotNone(repository.get_attendee(self.conn, attendee_id)["code"])
        unknown = self.post_webhook({"reference_number": "nope"})
        self.assertEqual(unknown.get_json(), {"ignored": True})


if __name__ == "__main__":
    unittest.main()
