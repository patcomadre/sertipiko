"""Shared pieces of the processing pipeline.

Each stage is a subclass of PipelineStage and overrides run(). The base
class's execute() times the stage, counts records in and out, and turns any
error into a 'failed' StageResult (polymorphism: the runner calls
execute() the same way for every stage).
"""
import time
from dataclasses import asdict, dataclass, field

from errors import PipelineError, SertipikoError
from models import Seminar


@dataclass
class StageResult:
    name: str
    status: str = "pending"          # done | failed | skipped
    records_in: int = 0
    records_out: int = 0
    rejected: int = 0
    seconds: float = 0.0
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PipelineContext:
    seminar: Seminar
    source_name: str
    conn: object = None                      # database connection for Store/Generate
    options: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    certificate_codes: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def reject(self, row: dict, stage: str, reason: str) -> None:
        """Keep the bad row with the reason so organizers can see and fix it."""
        raw = {k: v for k, v in row.items() if not k.startswith("_")}
        self.rejected.append({
            "row_number": row.get("_row", 0), "stage": stage, "reason": reason, "raw": raw,
        })


class PipelineStage:
    """Base class for every stage. Subclasses must override run()."""

    name = "stage"

    def run(self, ctx: PipelineContext) -> list:
        raise NotImplementedError(f"{type(self).__name__} must override run()")

    def execute(self, ctx: PipelineContext) -> StageResult:
        result = StageResult(name=self.name, records_in=len(ctx.rows))
        rejected_before = len(ctx.rejected)
        started = time.perf_counter()
        try:
            ctx.rows = self.run(ctx)
        except SertipikoError as exc:
            result.status = "failed"
            result.message = exc.message
            raise PipelineError(f"{self.name} failed: {exc.message}") from exc
        except Exception as exc:  # unexpected bug: still log it, then stop the run
            result.status = "failed"
            result.message = f"Unexpected error: {exc}"
            raise PipelineError(f"{self.name} failed unexpectedly.") from exc
        else:
            result.status = "skipped" if getattr(self, "skipped", False) else "done"
            result.records_out = len(ctx.rows)
        finally:
            result.rejected = len(ctx.rejected) - rejected_before
            result.seconds = round(time.perf_counter() - started, 4)
            ctx.stats.setdefault("stage_results", []).append(result)
        return result
