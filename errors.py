"""Custom exception classes used across Sertipiko.

Every error the system raises on purpose inherits from SertipikoError, so a
route can catch the whole family with one except clause and still show the
user a specific, friendly message.
"""


class SertipikoError(Exception):
    """Base class for every error raised on purpose by this system."""

    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(SertipikoError):
    """Input is missing, has the wrong type or is out of range."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


class DuplicateRecordError(SertipikoError):
    """A record that must be unique already exists (email, code, ...)."""

    status_code = 409


class NotFoundError(SertipikoError):
    """The requested record does not exist."""

    status_code = 404


class PermissionDeniedError(SertipikoError):
    """The signed-in user may not touch this record."""

    status_code = 403


class AuthError(SertipikoError):
    """Wrong email or password, or no session."""

    status_code = 401


class TemplateError(SertipikoError):
    """A certificate template uses an unknown or malformed placeholder."""


class CertificateCodeError(SertipikoError):
    """A certificate code has the wrong format or a bad checksum."""


class AcquireError(SertipikoError):
    """The participant CSV cannot be read (missing, empty, wrong headers)."""


class PipelineError(SertipikoError):
    """A pipeline stage failed in a way that stops the whole run."""


class ExternalServiceError(SertipikoError):
    """An external API (goQR, Brevo, Xendit) failed or timed out."""

    status_code = 502


class QRServiceError(ExternalServiceError):
    """goQR did not return a QR image."""


class EmailServiceError(ExternalServiceError):
    """The email API refused or failed to send a message."""


class PaymentServiceError(ExternalServiceError):
    """Xendit test-mode payment request failed."""
