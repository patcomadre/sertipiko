"""Runs the pipeline stages in order and logs every run.

Command line:
    python -m pipeline.run                         (sample CSV into seminar 1)
    python -m pipeline.run --seminar 3 --csv data/raw/participants_sample.csv
    python -m pipeline.run --no-pdf                (skip PDF rendering)

Stages: Acquire -> Validate -> Clean -> Process -> Store -> Generate.
Serve (REST API + pages) reads what Store saved.
"""
import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from config import BASE_DIR, Config
from errors import NotFoundError, PipelineError
from models import Seminar
from pipeline.acquire import AcquireStage
from pipeline.base import PipelineContext
from pipeline.clean import CleanStage
from pipeline.generate import GenerateStage
from pipeline.process import ProcessStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage
from services import database, repository

PROCESSED_DIR = BASE_DIR / "data" / "processed"
DEFAULT_CSV = BASE_DIR / "data" / "raw" / "participants_sample.csv"
STAGE_NAMES = ("Acquire", "Validate", "Clean", "Process", "Store", "Generate")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def build_stages(output_dir: str, base_url: str, path=None, text=None) -> list:
    return [
        AcquireStage(path=path, text=text),
        ValidateStage(),
        CleanStage(),
        ProcessStage(),
        StoreStage(),
        GenerateStage(output_dir, base_url),
    ]


def write_reports(run_id: int, summary: dict, rejected: list, log_dir: Path) -> None:
    """File output: one JSON line per run, plus a CSV of rejected rows."""
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "pipeline_log.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_id": run_id, **summary}) + "\n")
    if rejected:
        with open(log_dir / f"rejected_run_{run_id}.csv", "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["row_number", "stage", "reason", "raw"])
            for item in rejected:
                writer.writerow([item["row_number"], item["stage"], item["reason"], json.dumps(item["raw"])])


def run_pipeline(conn, seminar_id: int, *, path=None, text=None, source_name: str = "",
                 triggered_by: str = "cli", render_pdfs: bool = True,
                 output_dir: str = Config.CERT_OUTPUT_DIR, base_url: str = "http://127.0.0.1:5000",
                 log_dir: Path = PROCESSED_DIR) -> dict:
    """Run every stage; always save a run record, even when a stage fails."""
    seminar = Seminar.from_row(repository.get_seminar(conn, seminar_id))
    ctx = PipelineContext(seminar=seminar, source_name=source_name or str(path or "upload.csv"),
                          conn=conn, options={"render_pdfs": render_pdfs})
    started = _now()
    status = "done"
    error = ""
    records_in = 0
    for stage in build_stages(output_dir, base_url, path=path, text=text):
        try:
            stage.execute(ctx)
        except PipelineError as exc:
            status, error = "failed", exc.message
            break
        if stage.name == "Acquire":
            records_in = len(ctx.rows)

    results = [r.to_dict() for r in ctx.stats.get("stage_results", [])]
    ran = {r["name"] for r in results}
    for name in STAGE_NAMES:  # show stages that never ran because an earlier one failed
        if name not in ran:
            results.append({"name": name, "status": "not run", "records_in": 0, "records_out": 0,
                            "rejected": 0, "seconds": 0.0, "message": ""})
    records_out = len(ctx.rows) if status == "done" else 0
    finished = _now()
    run_id = repository.save_run(conn, seminar_id, ctx.source_name, status, records_in, records_out,
                                 ctx.rejected, results, triggered_by, started, finished)
    stats = {k: v for k, v in ctx.stats.items() if k != "stage_results"}
    summary = {"seminar_id": seminar_id, "status": status, "error": error, "records_in": records_in,
               "records_out": records_out, "rejected": len(ctx.rejected), "stats": stats,
               "stages": results, "started_at": started, "finished_at": finished}
    write_reports(run_id, summary, ctx.rejected, Path(log_dir))
    return {"run_id": run_id, **summary, "rejected_rows": ctx.rejected}


def print_summary(result: dict) -> None:
    print(f"\nPipeline run #{result['run_id']} for seminar {result['seminar_id']}: {result['status'].upper()}")
    if result["error"]:
        print(f"  Error: {result['error']}")
    print(f"  {'Stage':<10} {'Status':<8} {'In':>5} {'Out':>5} {'Rejected':>9} {'Seconds':>8}")
    for stage in result["stages"]:
        print(f"  {stage['name']:<10} {stage['status']:<8} {stage['records_in']:>5} "
              f"{stage['records_out']:>5} {stage['rejected']:>9} {stage['seconds']:>8.3f}")
    for item in result["rejected_rows"]:
        print(f"  - row {item['row_number']} rejected at {item['stage']}: {item['reason']}")
    print(f"  Stats: {json.dumps(result['stats'])}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the Sertipiko certificate pipeline.")
    parser.add_argument("--seminar", type=int, default=1, help="seminar id (default 1)")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="participant CSV file")
    parser.add_argument("--db", default=Config.DATABASE, help="SQLite database path")
    parser.add_argument("--no-pdf", action="store_true", help="skip PDF rendering")
    parser.add_argument("--base-url", default=Config.APP_BASE_URL or "http://127.0.0.1:5000")
    args = parser.parse_args(argv)

    conn = database.connect(args.db)
    database.init_db(conn)
    try:
        result = run_pipeline(conn, args.seminar, path=args.csv, source_name=Path(args.csv).name,
                              render_pdfs=not args.no_pdf, base_url=args.base_url)
    except NotFoundError as exc:
        print(f"Error: {exc.message} Run 'python -m scripts.seed' first.", file=sys.stderr)
        return 2
    finally:
        conn.close()
    print_summary(result)
    return 0 if result["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
