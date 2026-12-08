"""Domain classes: constructors, methods, inheritance and polymorphism."""
import unittest

from errors import ValidationError
from models import (Attendee, Certificate, Organizer, Participant, Seminar, User, attendance_distribution,
                    format_hours)


def fake_row(role="organizer", user_id=1):
    return {"id": user_id, "full_name": "Ana Reyes", "email": "ana@x.co", "password_hash": User.hash_password("secret123"),
            "role": role, "organization": "PSU"}


class TestUsers(unittest.TestCase):
    def test_from_row_builds_the_right_subclass(self):
        self.assertIsInstance(User.from_row(fake_row("organizer")), Organizer)
        self.assertIsInstance(User.from_row(fake_row("participant")), Participant)

    def test_unknown_role_raises(self):
        with self.assertRaises(ValidationError):
            User.from_row(fake_row("admin"))

    def test_password_is_hashed_and_checked(self):
        user = User.from_row(fake_row())
        self.assertTrue(user.check_password("secret123"))
        self.assertFalse(user.check_password("wrong"))

    def test_short_password_rejected(self):
        with self.assertRaises(ValidationError):
            User.hash_password("short")

    def test_password_hash_is_private(self):
        user = User.from_row(fake_row())
        self.assertFalse(hasattr(user, "__password_hash"))
        self.assertNotIn("password", str(user.to_dict()))

    def test_overridden_can_manage(self):
        seminar = {"organizer_id": 1}
        self.assertTrue(Organizer(1, "A", "a@x.co").can_manage(seminar))
        self.assertFalse(Organizer(2, "B", "b@x.co").can_manage(seminar))
        self.assertFalse(Participant(1, "C", "c@x.co").can_manage(seminar))
        self.assertFalse(User(1, "D", "d@x.co").can_manage(seminar))  # base class default

    def test_inherited_methods(self):
        participant = Participant(3, "Maria Clara", "m@x.co")
        self.assertEqual(participant.first_name(), "Maria")      # inherited from User
        self.assertEqual(participant.to_dict()["role"], "participant")
        self.assertEqual(participant.home_endpoint(), "pages.dashboard")  # overridden
        self.assertEqual(User(1, "", "x@x.co").home_endpoint(), "pages.index")


class TestAttendanceDistribution(unittest.TestCase):
    def setUp(self):
        self.seminar = Seminar(1, "T", "2026-01-01", 100, 80)

    def test_counts_each_band_and_eligible(self):
        bands = attendance_distribution([0, 19, 20, 79, 80, 100], self.seminar)
        self.assertEqual([b["count"] for b in bands], [2, 1, 0, 1, 2])
        self.assertEqual(bands[-1]["eligible"], 2)
        self.assertEqual(bands[3]["eligible"], 0)          # 79% is one minute short
        self.assertEqual(bands[0]["label"], "0-19%")
        self.assertEqual(bands[-1]["label"], "80-100%")    # 100% lands in the last band

    def test_empty_list_gives_zero_bars(self):
        bands = attendance_distribution([], self.seminar)
        self.assertEqual(sum(b["count"] for b in bands), 0)
        self.assertTrue(all(b["pct_of_max"] == 0 for b in bands))

    def test_bad_step_raises(self):
        with self.assertRaises(ValueError):
            attendance_distribution([10], self.seminar, step=30)


class TestSeminarRules(unittest.TestCase):
    def test_required_minutes_rounds_up(self):
        self.assertEqual(Seminar(1, "T", "2026-01-01", 100, 80).required_minutes(), 80)
        self.assertEqual(Seminar(1, "T", "2026-01-01", 95, 80).required_minutes(), 76)   # 76.0
        self.assertEqual(Seminar(1, "T", "2026-01-01", 90, 75).required_minutes(), 68)   # 67.5 -> 68

    def test_attendee_eligibility_boundary(self):
        seminar = Seminar(1, "T", "2026-01-01", 90, 75)
        self.assertTrue(Attendee("A", "a@x.co", 68).is_eligible(seminar))
        self.assertFalse(Attendee("A", "a@x.co", 67).is_eligible(seminar))

    def test_attendance_pct_capped_and_zero_duration(self):
        self.assertEqual(Attendee("A", "a@x.co", 150).attendance_pct(Seminar(1, "T", "d", 100)), 100.0)
        self.assertEqual(Attendee("A", "a@x.co", 5).attendance_pct(Seminar(1, "T", "d", 0)), 0.0)

    def test_is_paid_event(self):
        self.assertTrue(Seminar(1, "T", "d", 60, fee=100).is_paid_event())
        self.assertFalse(Seminar(1, "T", "d", 60).is_paid_event())

    def test_format_hours(self):
        self.assertEqual(format_hours(150), "2 hours and 30 minutes")
        self.assertEqual(format_hours(60), "1 hour")
        self.assertEqual(format_hours(1), "1 minute")
        self.assertEqual(format_hours(0), "0 minutes")

    def test_certificate_summary(self):
        cert = Certificate("CERT-1", "Ana", "Python 101", "2026-01-01", 100.0)
        self.assertIn("Python 101", cert.summary())


if __name__ == "__main__":
    unittest.main()
