"""Stage 2 - Validate: reject rows with missing, wrong-type or out-of-range values.

Several validator classes share one interface, check(row) (polymorphism).
"""
import re

from errors import ValidationError
from pipeline.base import PipelineContext, PipelineStage

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")


class RowValidator:
    """Base validator. Subclasses override check()."""

    def __init__(self, field: str):
        self.field = field

    def check(self, row: dict) -> None:
        raise NotImplementedError

    def _value(self, row: dict) -> str:
        return str(row.get(self.field, "") or "").strip()


class RequiredFieldValidator(RowValidator):
    def check(self, row: dict) -> None:
        if self._value(row) == "":
            raise ValidationError(f"{self.field.replace('_', ' ').capitalize()} is required.", self.field)


class NameValidator(RowValidator):
    ALLOWED_PUNCTUATION = set(" .-'")

    def check(self, row: dict) -> None:
        value = self._value(row)
        if not 2 <= len(value) <= 100:
            raise ValidationError("Name must be 2 to 100 characters.", self.field)
        if not any(ch.isalpha() for ch in value):
            raise ValidationError("Name must contain letters.", self.field)
        for ch in value:
            if ch.isalpha() or ch in self.ALLOWED_PUNCTUATION:
                continue
            raise ValidationError(f"Name has an invalid character: '{ch}'.", self.field)


class EmailValidator(RowValidator):
    def check(self, row: dict) -> None:
        value = self._value(row)
        if len(value) > 254 or not EMAIL_PATTERN.match(value):
            raise ValidationError(f"'{value}' is not a valid email address.", self.field)


class IntegerRangeValidator(RowValidator):
    def __init__(self, field: str, minimum: int, maximum: int):
        super().__init__(field)
        self.minimum = minimum
        self.maximum = maximum

    def check(self, row: dict) -> None:
        value = self._value(row)
        label = self.field.replace("_", " ")
        if value.startswith("-") and value[1:].isdigit():
            raise ValidationError(f"{label.capitalize()} cannot be negative ({value}).", self.field)
        if not value.isdigit():
            raise ValidationError(f"{label.capitalize()} must be a whole number, got '{value}'.", self.field)
        number = int(value)
        if number < self.minimum or number > self.maximum:
            raise ValidationError(
                f"{label.capitalize()} must be from {self.minimum} to {self.maximum}, got {number}.",
                self.field,
            )


def default_validators(duration_minutes: int) -> list[RowValidator]:
    return [
        RequiredFieldValidator("full_name"),
        RequiredFieldValidator("email"),
        RequiredFieldValidator("attended_minutes"),
        NameValidator("full_name"),
        EmailValidator("email"),
        IntegerRangeValidator("attended_minutes", 0, duration_minutes),
    ]


def validate_attendee_fields(row: dict, duration_minutes: int) -> None:
    """Used by forms and the REST API: raise the first ValidationError found."""
    for validator in default_validators(duration_minutes):
        validator.check(row)


class ValidateStage(PipelineStage):
    name = "Validate"

    def __init__(self, validators: list[RowValidator] | None = None):
        self._validators = validators

    def run(self, ctx: PipelineContext) -> list:
        validators = self._validators or default_validators(ctx.seminar.duration_minutes)
        valid = []
        for row in ctx.rows:
            try:
                for validator in validators:
                    validator.check(row)
            except ValidationError as exc:
                ctx.reject(row, self.name, exc.message)
                continue
            valid.append(row)
        return valid
