"""Attendee CSV export: the CSV builder and the organizer download route."""
import csv
import io
import unittest

from services import repository
from services.attendee_export import EXPORT_COLUMNS, build_attendees_csv, export_filename, safe_cell
from tests.helpers import OTHER_ORGANIZER, PARTICIPANT, AppTestCase


def read_csv(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


class TestBuildAttendeesCsv(unittest.TestCase):
    def test_writes_header_and_one_row_per_attendee(self):
        rows = read_csv(build_attendees_csv([
            {"full_name": "Ana Reyes", "email": "ana@example.com", "affiliation": "PSU", "attended_minutes": 80,
             "attendance_pct": 80.0, "payment_status": "free", "code": "SP-0001-ABCD", "delivery_status": "sent"},
        ]))
        self.assertEqual(rows[0], [title for title, _ in EXPORT_COLUMNS])
        self.assertEqual(rows[1], ["Ana Reyes", "ana@example.com", "PSU", "80", "80.0", "free", "SP-0001-ABCD", "sent"])

    def test_empty_list_gives_header_only(self):
        self.assertEqual(len(read_csv(build_attendees_csv([]))), 1)

    def test_missing_certificate_is_a_blank_cell(self):
        rows = read_csv(build_attendees_csv([{"full_name": "Ben Cruz", "email": "ben@example.com",
                                              "attended_minutes": 79, "code": None}]))
        self.assertEqual(rows[1][6], "")

    def test_commas_and_quotes_stay_in_one_cell(self):
        rows = read_csv(build_attendees_csv([{"full_name": 'Cruz, Ben "Benj"', "email": "ben@example.com"}]))
        self.assertEqual(rows[1][0], 'Cruz, Ben "Benj"')

    def test_formula_cells_are_neutralized(self):
        self.assertEqual(safe_cell("=HYPERLINK(\"http://x\")"), "'=HYPERLINK(\"http://x\")")
        self.assertEqual(safe_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(safe_cell("Ana"), "Ana")
        self.assertEqual(safe_cell(None), "")

    def test_raises_on_wrong_input_type(self):
        with self.assertRaises(TypeError):
            build_attendees_csv("not a list")

    def test_export_filename(self):
        self.assertEqual(export_filename("Python for Data Cleaning"), "attendees_Python_for_Data_Cleaning.csv")
        self.assertEqual(export_filename("!!!"), "attendees_seminar.csv")
        self.assertLessEqual(len(export_filename("x" * 100)), len("attendees_.csv") + 40)


class TestAttendeesCsvRoute(AppTestCase):
    def setUp(self):
        super().setUp()
        repository.add_attendee(self.conn, self.seminar_id, {
            "full_name": "Ana Reyes", "email": "ana@example.com", "attended_minutes": "100"})
        repository.add_attendee(self.conn, self.seminar_id, {
            "full_name": "Ben Cruz", "email": "ben@example.com", "attended_minutes": "10"})
        self.url = f"/seminars/{self.seminar_id}/attendees.csv"

    def test_owner_downloads_csv(self):
        self.form_login()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/csv")
        self.assertIn('attachment; filename="attendees_Testing_Seminar.csv"', response.headers["Content-Disposition"])
        rows = read_csv(response.data.decode("utf-8-sig"))
        self.assertEqual(len(rows), 3)  # header + 2 attendees
        by_name = {row[0]: row for row in rows[1:]}
        self.assertTrue(by_name["Ana Reyes"][6])       # earned a certificate code
        self.assertEqual(by_name["Ben Cruz"][6], "")   # 10 of 100 minutes: no certificate

    def test_seminar_page_shows_download_button(self):
        self.form_login()
        self.assertIn(b"Download attendee list (CSV)", self.client.get(f"/seminars/{self.seminar_id}").data)

    def test_other_organizer_and_participant_get_403(self):
        for who in (OTHER_ORGANIZER, PARTICIPANT):
            self.form_login(who)
            self.assertEqual(self.client.get(self.url).status_code, 403, who["email"])

    def test_signed_out_user_is_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_unknown_seminar_404(self):
        self.form_login()
        self.assertEqual(self.client.get("/seminars/999/attendees.csv").status_code, 404)


if __name__ == "__main__":
    unittest.main()
