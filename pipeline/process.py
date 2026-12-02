"""Stage 4 - Process: apply the certificate rule to every attendee."""
from models import Attendee
from pipeline.base import PipelineContext, PipelineStage


class ProcessStage(PipelineStage):
    """Computes attendance % and decides who earns a certificate."""

    name = "Process"

    def run(self, ctx: PipelineContext) -> list:
        seminar = ctx.seminar
        eligible_count = 0
        total_pct = 0.0
        for row in ctx.rows:
            attendee = Attendee(row["full_name"], row["email"], row["attended_minutes"], row["affiliation"])
            row["attendance_pct"] = attendee.attendance_pct(seminar)
            row["eligible"] = attendee.is_eligible(seminar)
            total_pct += row["attendance_pct"]
            if row["eligible"]:
                eligible_count += 1
        count = len(ctx.rows)
        ctx.stats["eligible"] = eligible_count
        ctx.stats["not_eligible"] = count - eligible_count
        ctx.stats["average_attendance_pct"] = round(total_pct / count, 2) if count else 0.0
        ctx.stats["required_minutes"] = seminar.required_minutes()
        return ctx.rows
