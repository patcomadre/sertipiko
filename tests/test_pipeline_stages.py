"""Every pipeline stage: a positive, a negative and a boundary case."""
import unittest
from pathlib import Path

from errors import AcquireError, PipelineError
from models import Seminar
from pipeline.acquire import AcquireStage, decode_upload, read_participant_csv
from pipeline.base import PipelineContext, PipelineStage
from pipeline.clean import CleanStage, clean_rows, smart_title
from pipeline.generate import GenerateStage, certificate_path
from pipeline.process import ProcessStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage
from services import repository
from tests.helpers import CSV_TEXT, DbTestCase

SEMINAR = Seminar(id=1, title="T", event_date="2026-11-20", duration_minutes=100, min_attendance_pct=80)


def ctx_with(rows, seminar=SEMINAR, conn=None, **options):
    return PipelineContext(seminar=seminar, source_name="test.csv", conn=conn, rows=rows, options=options)


def row(name="Ana Reyes", email="ana@example.com", minutes="80", affiliation="", line=2):
    return {"full_name": name, "email": email, "attended_minutes": minutes, "affiliation": affiliation, "_row": line}


class TestAcquire(unittest.TestCase):
    def test_reads_rows_and_normalizes_headers(self):
        rows = read_participant_csv(CSV_TEXT)
        self.assertEqual(len(rows), 8)
        self.assertIn("attended_minutes", rows[0])
        self.assertEqual(rows[0]["_row"], 2)

    def test_header_aliases_are_accepted(self):
        rows = read_participant_csv("Name,E-mail,Minutes\nAna,ana@example.com,5\n")
        self.assertEqual(rows[0]["full_name"], "Ana")

    def test_missing_required_column_raises(self):
        with self.assertRaises(AcquireError):
            read_participant_csv("name,email\nAna,ana@example.com\n")

    def test_empty_file_raises(self):
        with self.assertRaises(AcquireError):
            read_participant_csv("   \n")

    def test_wrong_type_raises_type_error(self):
        with self.assertRaises(TypeError):
            read_participant_csv(b"bytes are not text")

    def test_boundary_header_only_gives_zero_rows_and_blank_lines_skipped(self):
        self.assertEqual(read_participant_csv("full_name,email,attended_minutes\n"), [])
        rows = read_participant_csv("full_name,email,attended_minutes\n,,\nAna,a@b.co,1\n")
        self.assertEqual(len(rows), 1)

    def test_stage_missing_file_raises_acquire_error(self):
        with self.assertRaises(AcquireError):
            AcquireStage(path=Path("does/not/exist.csv")).run(ctx_with([]))

    def test_stage_needs_path_or_text(self):
        with self.assertRaises(AcquireError):
            AcquireStage()

    def test_decode_upload_handles_utf8_bom_and_cp1252(self):
        self.assertEqual(decode_upload("﻿Peña".encode("utf-8")), "Peña")
        self.assertEqual(decode_upload("Peña".encode("cp1252")), "Peña")


class TestValidate(unittest.TestCase):
    def run_stage(self, rows):
        ctx = ctx_with(rows)
        return ValidateStage().run(ctx), ctx.rejected

    def test_valid_row_passes(self):
        valid, rejected = self.run_stage([row()])
        self.assertEqual(len(valid), 1)
        self.assertEqual(rejected, [])

    def test_bad_rows_are_rejected_with_reason(self):
        valid, rejected = self.run_stage([
            row(name=""), row(email="not-an-email"), row(minutes="-5"), row(minutes="two hours"),
            row(name="R2-D2"),
        ])
        self.assertEqual(valid, [])
        reasons = " | ".join(r["reason"] for r in rejected)
        self.assertIn("required", reasons)
        self.assertIn("not a valid email", reasons)
        self.assertIn("cannot be negative", reasons)
        self.assertIn("whole number", reasons)
        self.assertIn("invalid character", reasons)

    def test_boundary_minutes_zero_and_full_duration_pass_but_one_more_fails(self):
        valid, rejected = self.run_stage([row(minutes="0"), row(minutes="100"), row(minutes="101")])
        self.assertEqual(len(valid), 2)
        self.assertIn("from 0 to 100", rejected[0]["reason"])


class TestClean(unittest.TestCase):
    def test_trims_title_cases_and_converts(self):
        cleaned, duplicates = clean_rows([row(name="  jUAN   dela CRUZ-santos ", email=" JUAN@Example.COM ")])
        self.assertEqual(cleaned[0]["full_name"], "Juan dela Cruz-Santos")
        self.assertEqual(cleaned[0]["email"], "juan@example.com")
        self.assertEqual(cleaned[0]["attended_minutes"], 80)
        self.assertEqual(duplicates, [])

    def test_duplicate_emails_are_dropped(self):
        rows = [row(email="a@example.com", line=2), row(email="A@EXAMPLE.com", line=5)]
        ctx = ctx_with(rows)
        cleaned = CleanStage().run(ctx)
        self.assertEqual(len(cleaned), 1)
        self.assertIn("first seen on row 2", ctx.rejected[0]["reason"])

    def test_raises_on_wrong_input_type(self):
        with self.assertRaises(TypeError):
            clean_rows("not a list")

    def test_boundary_empty_list(self):
        self.assertEqual(clean_rows([]), ([], []))

    def test_particle_at_start_is_capitalized(self):
        self.assertEqual(smart_title("de leon maria"), "De Leon Maria")


class TestProcess(unittest.TestCase):
    def rows(self, *minutes):
        return [{"full_name": "A", "email": f"{i}@x.co", "affiliation": "", "attended_minutes": m, "_row": i}
                for i, m in enumerate(minutes)]

    def test_full_attendance_is_eligible(self):
        ctx = ctx_with(self.rows(100))
        result = ProcessStage().run(ctx)
        self.assertTrue(result[0]["eligible"])
        self.assertEqual(result[0]["attendance_pct"], 100.0)

    def test_short_attendance_is_not_eligible(self):
        ctx = ctx_with(self.rows(10))
        ProcessStage().run(ctx)
        self.assertFalse(ctx.rows[0]["eligible"])
        self.assertEqual(ctx.stats["not_eligible"], 1)

    def test_boundary_exactly_80_percent_passes_79_fails(self):
        ctx = ctx_with(self.rows(80, 79))
        ProcessStage().run(ctx)
        self.assertEqual([r["eligible"] for r in ctx.rows], [True, False])
        self.assertEqual(ctx.stats["average_attendance_pct"], 79.5)

    def test_boundary_no_rows(self):
        ctx = ctx_with([])
        self.assertEqual(ProcessStage().run(ctx), [])
        self.assertEqual(ctx.stats["average_attendance_pct"], 0.0)


class TestStoreAndGenerate(DbTestCase):
    def processed(self, *people):
        seminar = Seminar.from_row(repository.get_seminar(self.conn, self.seminar_id))
        ctx = ctx_with([{"full_name": n, "email": e, "affiliation": "", "attended_minutes": m, "_row": 2}
                        for n, e, m in people], seminar=seminar, conn=self.conn)
        ProcessStage().run(ctx)
        return ctx

    def test_store_saves_attendees_and_issues_codes_for_eligible_only(self):
        ctx = self.processed(("Ana", "ana@example.com", 100), ("Ben", "ben@example.com", 10))
        StoreStage().run(ctx)
        self.assertEqual(len(repository.list_attendees(self.conn, self.seminar_id)), 2)
        self.assertEqual(len(ctx.certificate_codes), 1)

    def test_store_reimport_updates_instead_of_duplicating(self):
        StoreStage().run(self.processed(("Ana", "ana@example.com", 10)))
        ctx = self.processed(("Ana Reyes", "ana@example.com", 100))
        StoreStage().run(ctx)
        attendees = repository.list_attendees(self.conn, self.seminar_id)
        self.assertEqual(len(attendees), 1)
        self.assertEqual(attendees[0]["full_name"], "Ana Reyes")
        self.assertIsNotNone(attendees[0]["code"])

    def test_store_without_connection_raises(self):
        ctx = self.processed(("Ana", "ana@example.com", 100))
        ctx.conn = None
        with self.assertRaises(PipelineError):
            StoreStage().run(ctx)

    def test_generate_writes_one_pdf_per_certificate(self):
        ctx = self.processed(("Ana", "ana@example.com", 100))
        StoreStage().run(ctx)
        GenerateStage(self.tmp / "certs", "http://test.local").run(ctx)
        path = certificate_path(self.tmp / "certs", self.seminar_id, ctx.certificate_codes[0])
        self.assertTrue(path.read_bytes().startswith(b"%PDF"))

    def test_generate_boundary_no_certificates_writes_nothing(self):
        ctx = self.processed(("Ben", "ben@example.com", 1))
        StoreStage().run(ctx)
        GenerateStage(self.tmp / "certs", "http://test.local").run(ctx)
        self.assertEqual(ctx.stats["pdfs_written"], 0)

    def test_generate_can_be_skipped(self):
        ctx = self.processed(("Ana", "ana@example.com", 100))
        ctx.options["render_pdfs"] = False
        StoreStage().run(ctx)
        stage = GenerateStage(self.tmp / "certs", "http://test.local")
        result = stage.execute(ctx)
        self.assertEqual(result.status, "skipped")
        self.assertFalse((self.tmp / "certs").exists())


class TestStageBaseClass(unittest.TestCase):
    def test_base_run_must_be_overridden(self):
        with self.assertRaises(NotImplementedError):
            PipelineStage().run(ctx_with([]))

    def test_execute_records_failure_and_raises_pipeline_error(self):
        class Broken(PipelineStage):
            name = "Broken"

            def run(self, ctx):
                raise AcquireError("boom")

        ctx = ctx_with([row()])
        with self.assertRaises(PipelineError):
            Broken().execute(ctx)
        result = ctx.stats["stage_results"][0]
        self.assertEqual((result.status, result.message), ("failed", "boom"))

    def test_execute_counts_records_in_and_out(self):
        ctx = ctx_with([row(), row(email="bad")])
        result = ValidateStage().execute(ctx)
        self.assertEqual((result.records_in, result.records_out, result.rejected), (2, 1, 1))


if __name__ == "__main__":
    unittest.main()
