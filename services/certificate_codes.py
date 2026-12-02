"""Unique certificate codes with a check number.

Format: CERT-0007-K3M9QX-42
        |    |    |      +-- checksum (weighted sum of the characters % 97)
        |    |    +--------- 6 random characters (no look-alikes such as 0/O, 1/I)
        |    +-------------- seminar id, zero padded
        +------------------- fixed prefix

The checksum lets the verification page reject a mistyped code before it
even asks the database.
"""
import re
import secrets

from errors import CertificateCodeError

PREFIX = "CERT"
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
RANDOM_LENGTH = 6
MAX_ATTEMPTS = 20
# 31 ** 6 = 887,503,681 possible codes per seminar, so a collision is rare and
# 20 retries are plenty.
CODE_SPACE = len(ALPHABET) ** RANDOM_LENGTH
CODE_PATTERN = re.compile(r"^CERT-(\d{4})-([A-Z0-9]{6})-(\d{2})$")


def checksum(text: str) -> int:
    """Weighted character sum modulo 97 (same idea as IBAN check digits)."""
    total = 0
    for position, char in enumerate(text, start=1):
        total += position * ord(char)
    return total % 97


def make_code(seminar_id: int, rng=secrets) -> str:
    if not isinstance(seminar_id, int) or seminar_id <= 0 or seminar_id > 9999:
        raise CertificateCodeError("Seminar id must be a whole number from 1 to 9999.")
    random_part = "".join(rng.choice(ALPHABET) for _ in range(RANDOM_LENGTH))
    body = f"{seminar_id:04d}-{random_part}"
    return f"{PREFIX}-{body}-{checksum(body):02d}"


def normalize_code(raw: str) -> str:
    """Trim spaces and upper-case what a person typed or scanned."""
    if not isinstance(raw, str):
        raise CertificateCodeError("Certificate code must be text.")
    return raw.strip().upper().replace(" ", "")


def validate_code(raw: str) -> str:
    """Return the normalized code or raise CertificateCodeError."""
    code = normalize_code(raw)
    match = CODE_PATTERN.match(code)
    if match is None:
        raise CertificateCodeError(
            "That does not look like a certificate code. Expected CERT-0000-XXXXXX-00."
        )
    seminar_part, random_part, check_part = match.groups()
    if checksum(f"{seminar_part}-{random_part}") != int(check_part):
        raise CertificateCodeError("The code's check number does not match. Check for a typo.")
    return code


def generate_unique_code(seminar_id: int, existing: set, rng=secrets) -> str:
    """Make a code that is not in `existing` (a set gives O(1) membership checks)."""
    if len(existing) >= CODE_SPACE:
        raise CertificateCodeError("No certificate codes are left for this seminar.")
    attempts = 0
    while attempts < MAX_ATTEMPTS:
        attempts += 1
        code = make_code(seminar_id, rng)
        if code not in existing:
            existing.add(code)
            return code
    raise CertificateCodeError("Could not create a unique certificate code. Try again.")
