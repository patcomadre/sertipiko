"""Sir Ferrer's additions: color-coded import results and a signature image on certificates."""
import base64
import io
import unittest

from PIL import Image

from errors import ValidationError
from pipeline.run import run_pipeline
from services import database, repository
from services.pdf_renderer import render_certificate
from services.signature_image import MAX_UPLOAD_BYTES, prepare_signature, signature_bytes
from tests.helpers import CSV_TEXT, FAKE_PNG, AppTestCase, DbTestCase


def signature_scan(fmt: str = "PNG") -> bytes:
    """A fake scan: white paper (400 x 200) with a dark stroke in the middle."""
    image = Image.new("RGB", (400, 200), "white")
    for x in range(100, 300):
        for y in range(95, 105):
            image.putpixel((x, y), (20, 20, 60))
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


class TestPrepareSignature(unittest.TestCase):
    def test_paper_becomes_transparent_and_image_is_trimmed(self):
        png = base64.b64decode(prepare_signature(signature_scan()))
        image = Image.open(io.BytesIO(png))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.size, (200, 10))              # trimmed to the ink stroke
        self.assertEqual(image.getpixel((100, 5))[3], 255)   # ink stays solid

    def test_jpg_is_accepted(self):
        self.assertTrue(prepare_signature(signature_scan("JPEG")))

    def test_rejects_empty_large_and_non_images(self):
        for raw, message in ((b"", "Choose"), (b"x" * (MAX_UPLOAD_BYTES + 1), "1 MB"),
                             (b"not an image", "not a readable")):
            with self.assertRaises(ValidationError) as ctx:
                prepare_signature(raw)
            self.assertIn(message, ctx.exception.message)

    def test_rejects_other_formats(self):
        buffer = io.BytesIO()
        Image.new("RGB", (40, 20), "black").save(buffer, format="GIF")
        with self.assertRaises(ValidationError):
            prepare_signature(buffer.getvalue())

    def test_blank_paper_is_rejected(self):
        buffer = io.BytesIO()
        Image.new("RGB", (100, 50), "white").save(buffer, format="PNG")
        with self.assertRaises(ValidationError) as ctx:
            prepare_signature(buffer.getvalue())
        self.assertIn("No signature", ctx.exception.message)

    def test_signature_bytes_handles_missing_and_broken_values(self):
        self.assertIsNone(signature_bytes(""))
        self.assertIsNone(signature_bytes(None))
        self.assertIsNone(signature_bytes("%%% not base64"))


class TestSignatureOnCertificate(DbTestCase):
    def test_old_database_gets_the_new_column(self):
        if database.is_postgres(self.conn):
            self.skipTest("SQLite-only check")
        self.conn.execute("ALTER TABLE certificate_templates DROP COLUMN signature_png")
        database.init_db(self.conn)
        self.assertEqual(repository.get_template(self.conn, self.seminar_id)["signature_png"], "")

    def test_saved_signature_reaches_the_pdf_data_and_pdf(self):
        repository.save_signature(self.conn, self.seminar_id, prepare_signature(signature_scan()))
        repository.add_attendee(self.conn, self.seminar_id, {
            "full_name": "Ana Reyes", "email": "ana@example.com", "attended_minutes": "100"})
        cert = repository.list_certificates(self.conn, seminar_id=self.seminar_id)[0]
        data = repository.certificate_render_data(cert, "http://test.local")
        self.assertTrue(data["signature_png"])
        with_sig = render_certificate(data, fetch_qr=lambda _url: FAKE_PNG)
        without_sig = render_certificate({**data, "signature_png": ""}, fetch_qr=lambda _url: FAKE_PNG)
        self.assertTrue(with_sig.startswith(b"%PDF"))
        self.assertGreater(len(with_sig), len(without_sig))  # the image is embedded


class TestTemplateSignatureUpload(AppTestCase):
    def post_template(self, **files_and_fields):
        data = {"csrf_token": self.csrf(), "heading": "Certificate of Participation",
                "body": "This certifies that {name} attended {seminar}.", "signatory_name": "Dr. Test",
                "signatory_title": "Dean", "accent_color": "#1f4e79", **files_and_fields}
        return self.client.post(f"/seminars/{self.seminar_id}/template", data=data,
                                content_type="multipart/form-data")

    def stored(self) -> str:
        return repository.get_template(self.conn, self.seminar_id)["signature_png"]

    def test_upload_shows_preview_then_remove(self):
        self.form_login()
        response = self.post_template(signature=(io.BytesIO(signature_scan()), "sgd.png"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.stored())
        self.assertIn(b"data:image/png;base64,", self.client.get(f"/seminars/{self.seminar_id}/template").data)
        self.assertEqual(self.client.get(f"/seminars/{self.seminar_id}/template/preview.pdf").status_code, 200)
        self.assertEqual(self.post_template(remove_signature="1").status_code, 302)
        self.assertEqual(self.stored(), "")

    def test_bad_file_saves_nothing(self):
        self.form_login()
        response = self.post_template(heading="Changed heading",
                                      signature=(io.BytesIO(b"not an image"), "sgd.png"))
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"not a readable", response.data)
        template = repository.get_template(self.conn, self.seminar_id)
        self.assertEqual(template["signature_png"], "")
        self.assertNotEqual(template["heading"], "Changed heading")

    def test_other_organizer_cannot_upload(self):
        from tests.helpers import OTHER_ORGANIZER
        self.form_login(OTHER_ORGANIZER)
        response = self.post_template(signature=(io.BytesIO(signature_scan()), "sgd.png"))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.stored(), "")


class TestColorCoding(AppTestCase):
    def setUp(self):
        super().setUp()
        self.run = run_pipeline(self.conn, self.seminar_id, text=CSV_TEXT, source_name="test.csv",
                                output_dir=self.tmp / "certs", base_url="http://test.local", render_pdfs=False)
        self.form_login()

    def test_attendee_rows_are_colored_by_certificate_status(self):
        html = self.client.get(f"/seminars/{self.seminar_id}").data.decode()
        # CSV_TEXT: Paula, Ana and Fail Mail earn certificates; Ben is one minute short.
        self.assertEqual(html.count('class="row-ok"'), 3)
        self.assertEqual(html.count('class="row-bad"'), 1)
        self.assertIn("Green: certificate issued (3)", html)
        self.assertIn("Red: below 80%, no certificate (1)", html)

    def test_rejected_rows_are_colored_by_stage(self):
        html = self.client.get(f"/pipeline?run={self.run['run_id']}").data.decode()
        self.assertEqual(html.count('class="row-bad"'), 3)    # blank name, bad email, negative minutes
        self.assertEqual(html.count('class="row-warn"'), 1)   # duplicate email removed by Clean
        self.assertIn("Yellow: duplicate email", html)


if __name__ == "__main__":
    unittest.main()
