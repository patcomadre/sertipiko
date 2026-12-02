"""User accounts: a base User class and one subclass per role."""
import os

from werkzeug.security import check_password_hash, generate_password_hash

from errors import ValidationError

MIN_PASSWORD_LENGTH = 8
HASH_METHOD = os.getenv("PASSWORD_HASH_METHOD", "scrypt")


class User:
    """A signed-in person. Subclasses decide what each role may do."""

    role = "user"

    def __init__(self, user_id, full_name, email, password_hash="", organization=""):
        self.id = user_id
        self.full_name = full_name
        self.email = email
        self.organization = organization
        self.__password_hash = password_hash  # private: never leaves the object

    # --- password handling -------------------------------------------------
    @staticmethod
    def hash_password(password: str) -> str:
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise ValidationError(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters.", "password"
            )
        return generate_password_hash(password, method=HASH_METHOD)

    def check_password(self, password: str) -> bool:
        if not self.__password_hash:
            return False
        return check_password_hash(self.__password_hash, password)

    # --- behaviour that the subclasses override ------------------------------
    def home_endpoint(self) -> str:
        return "pages.index"

    def can_manage(self, seminar: dict) -> bool:
        return False

    def first_name(self) -> str:
        return self.full_name.split()[0] if self.full_name.strip() else ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "role": self.role,
            "organization": self.organization,
        }

    @staticmethod
    def from_row(row) -> "User":
        """Build the right subclass from a database row (dictionary lookup)."""
        classes = {"organizer": Organizer, "participant": Participant}
        cls = classes.get(row["role"])
        if cls is None:
            raise ValidationError(f"Unknown role: {row['role']}", "role")
        return cls(row["id"], row["full_name"], row["email"], row["password_hash"], row["organization"])


class Organizer(User):
    """Creates seminars, imports attendance and sends certificates."""

    role = "organizer"

    def home_endpoint(self) -> str:
        return "pages.dashboard"

    def can_manage(self, seminar: dict) -> bool:
        return seminar is not None and seminar["organizer_id"] == self.id


class Participant(User):
    """Joins seminars, pays fees and downloads their own certificates."""

    role = "participant"

    def home_endpoint(self) -> str:
        return "pages.dashboard"

    def can_manage(self, seminar: dict) -> bool:
        return False  # participants never manage seminars


ROLES = ("organizer", "participant")
