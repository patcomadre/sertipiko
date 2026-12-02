"""Run the same Clean/Validate checks against the AI-slop version and ours.

    python ai-slop/run_slop_tests.py

Prints a pass/fail table. The engineered version is ValidateStage + CleanStage
from pipeline/; the slop version is ai-slop/slop_clean.py.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from models import Seminar  # noqa: E402
from pipeline.base import PipelineContext  # noqa: E402
from pipeline.clean import CleanStage  # noqa: E402
from pipeline.validate import ValidateStage  # noqa: E402
from slop_clean import process_participants  # noqa: E402

SEMINAR = Seminar(1, "Test", "2026-11-20", duration_minutes=100)


def engineered(rows):
    ctx = PipelineContext(seminar=SEMINAR, source_name="t", rows=[dict(r, _row=i + 2) for i, r in enumerate(rows)])
    ctx.rows = ValidateStage().run(ctx)
    ctx.rows = CleanStage().run(ctx)
    return ctx.rows, ctx.rejected


def slop(rows):
    return process_participants([dict(r) for r in rows]), None


def person(name="Ana Reyes", email="ana@example.com", minutes="80"):
    return {"full_name": name, "email": email, "attended_minutes": minutes, "affiliation": ""}


CHECKS = [
    ("collapses extra spaces in names",
     lambda f: f([person(name="  ana    reyes ")])[0][0]["full_name"] == "Ana Reyes"),
    ("keeps 'dela' lower-case in Filipino surnames",
     lambda f: f([person(name="juan dela cruz")])[0][0]["full_name"] == "Juan dela Cruz"),
    ("lower-cases emails",
     lambda f: f([person(email="Ana@Example.COM")])[0][0]["email"] == "ana@example.com"),
    ("drops duplicates regardless of letter case",
     lambda f: len(f([person(), person(email="ANA@example.com")])[0]) == 1),
    ("rejects a row with a blank name",
     lambda f: len(f([person(name="")])[0]) == 0),
    ("rejects negative minutes",
     lambda f: len(f([person(minutes="-5")])[0]) == 0),
    ("rejects minutes longer than the seminar",
     lambda f: len(f([person(minutes="500")])[0]) == 0),
    ("rejects 'ana@example' (no domain ending)",
     lambda f: len(f([person(email="ana@example")])[0]) == 0),
    ("keeps a reason for every rejected row",
     lambda f: (f([person(minutes="abc")])[1] or [{}])[0].get("reason", "") != ""),
]


def run(fn):
    results = []
    for _label, check in CHECKS:
        try:
            results.append(bool(check(fn)))
        except Exception:
            results.append(False)
    return results


def main():
    ours, theirs = run(engineered), run(slop)
    width = max(len(label) for label, _ in CHECKS)
    print(f"{'Check':<{width}}  Slop  Engineered")
    for (label, _), a, b in zip(CHECKS, theirs, ours):
        print(f"{label:<{width}}  {'PASS' if a else 'FAIL'}  {'PASS' if b else 'FAIL'}")
    print(f"\nSlop passed {sum(theirs)}/{len(CHECKS)}; engineered passed {sum(ours)}/{len(CHECKS)}.")
    return 0 if all(ours) else 1


if __name__ == "__main__":
    sys.exit(main())
