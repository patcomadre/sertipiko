"""Stage 5 - Store: save attendees and issue certificate codes in the database."""
from errors import PipelineError
from pipeline.base import PipelineContext, PipelineStage
from services import repository
from services.database import DatabaseError


class StoreStage(PipelineStage):
    name = "Store"

    def run(self, ctx: PipelineContext) -> list:
        if ctx.conn is None:
            raise PipelineError("Store stage needs a database connection.")
        codes = repository.existing_codes(ctx.conn)  # one query, then set lookups
        issued = []
        try:
            for row in ctx.rows:
                attendee_id = repository.upsert_attendee(ctx.conn, ctx.seminar.id, row, ctx.seminar.fee)
                code = repository.sync_certificate(ctx.conn, attendee_id, codes=codes, commit=False)
                row["attendee_id"] = attendee_id
                row["code"] = code
                if code:
                    issued.append(code)
            ctx.conn.commit()
        except DatabaseError as exc:
            ctx.conn.rollback()  # all or nothing: no half-imported file
            raise PipelineError(f"Database error while saving: {exc}") from exc
        ctx.certificate_codes = issued
        ctx.stats["certificates_issued"] = len(issued)
        return ctx.rows
