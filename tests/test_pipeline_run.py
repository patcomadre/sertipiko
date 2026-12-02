"""The whole pipeline from CSV text to stored certificates and a run log."""
import json
import unittest

from errors import NotFoundError
from pipeline.run import run_pipeline
from services import repository
from tests.helpers import CSV_TEXT, DbTestCase


class TestRunPipeline(DbTestCase):
    def run_it(self, text=CSV_TEXT, **kwargs):
        return run_pipeline(self.conn, self.seminar_id, text=text, source_name="t.csv",
                            output_dir=str(self.tmp / "certs"), log_dir=self.tmp / "logs",
                            base_url="http://test.local", **kwargs)

    def test_end_to_end_counts(self):
        result = self.run_it()
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["records_in"], 8)
        self.assertEqual(result["rejected"], 4)       # blank name, bad email, negative, duplicate
        self.assertEqual(result["records_out"], 4)
        self.assertEqual(result["stats"]["certificates_issued"], 3)  # Paula, Ana (80%), Fail Mail
        self.assertEqual([s["status"] for s in result["stages"]], ["done"] * 6)

    def test_run_is_saved_with_rejected_rows_and_log_files(self):
        result = self.run_it()
        saved = repository.get_run(self.conn, result["run_id"])
        self.assertEqual(len(saved["rejected_rows"]), 4)
        self.assertEqual(saved["stages"][0]["name"], "Acquire")
        log_line = (self.tmp / "logs" / "pipeline_log.jsonl").read_text(encoding="utf-8").strip()
        self.assertEqual(json.loads(log_line)["run_id"], result["run_id"])
        self.assertTrue((self.tmp / "logs" / f"rejected_run_{result['run_id']}.csv").exists())

    def test_failed_acquire_is_logged_and_later_stages_not_run(self):
        result = self.run_it(text="wrong,headers\n1,2\n")
        self.assertEqual(result["status"], "failed")
        self.assertIn("Missing column", result["error"])
        self.assertEqual(result["stages"][0]["status"], "failed")
        self.assertEqual(result["stages"][1]["status"], "not run")
        self.assertEqual(repository.get_run(self.conn, result["run_id"])["status"], "failed")

    def test_unknown_seminar_raises(self):
        with self.assertRaises(NotFoundError):
            run_pipeline(self.conn, 999, text=CSV_TEXT, log_dir=self.tmp / "logs")

    def test_render_pdfs_false_skips_generate(self):
        result = self.run_it(render_pdfs=False)
        self.assertEqual(result["stages"][-1]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
