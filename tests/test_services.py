"""Codes, templates, PDF rendering and the external API clients (all mocked)."""
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from errors import (CertificateCodeError, EmailServiceError, PaymentServiceError, QRServiceError,
                    TemplateError, ValidationError)
from services import qr_service
from services.certificate_codes import checksum, generate_unique_code, make_code, validate_code
from services.email_service import BrevoEmailSender, EmailMessage, SimulatedEmailSender, build_sender
from services.payment_service import SANDBOX_API, HitPayGateway
from services.pdf_renderer import fit_font_size, hex_to_rgb, pdf_safe, render_certificate
from services.template_renderer import check_template, placeholders_in, pretty_date, render
from tests.helpers import FAKE_PNG


def fake_response(status=200, json_data=None, content=b"", content_type="application/json"):
    response = mock.Mock()
    response.status_code = status
    response.content = content
    response.headers = {"Content-Type": content_type}
    response.json.return_value = json_data or {}
    if status >= 400:
        error = requests.HTTPError(f"HTTP {status}")
        error.response = response
        response.raise_for_status.side_effect = error
    else:
        response.raise_for_status.return_value = None
    return response


class TestCertificateCodes(unittest.TestCase):
    def test_made_code_validates(self):
        code = make_code(7, random.Random(1))
        self.assertTrue(code.startswith("CERT-0007-"))
        self.assertEqual(validate_code(code.lower() + "  "), code)

    def test_typo_breaks_checksum(self):
        code = make_code(7, random.Random(1))
        typo = code[:10] + ("A" if code[10] != "A" else "B") + code[11:]
        with self.assertRaises(CertificateCodeError):
            validate_code(typo)

    def test_bad_format_and_type(self):
        with self.assertRaises(CertificateCodeError):
            validate_code("hello")
        with self.assertRaises(CertificateCodeError):
            validate_code(12345)

    def test_seminar_id_boundaries(self):
        self.assertTrue(make_code(9999).startswith("CERT-9999-"))
        for bad in (0, 10000, "3"):
            with self.assertRaises(CertificateCodeError):
                make_code(bad)

    def test_unique_code_avoids_existing(self):
        existing = {make_code(1, random.Random(5))}
        code = generate_unique_code(1, existing, random.Random(5))  # first try collides
        self.assertNotIn(code, existing - {code})
        self.assertEqual(len(existing), 2)

    def test_gives_up_when_always_colliding(self):
        rng = mock.Mock()
        rng.choice.return_value = "A"
        with self.assertRaises(CertificateCodeError):
            generate_unique_code(1, {f"CERT-0001-AAAAAA-{checksum('0001-AAAAAA'):02d}"}, rng)


class TestTemplateRenderer(unittest.TestCase):
    def test_render_fills_placeholders(self):
        self.assertEqual(render("Hi {name} of { Seminar }", {"name": "Ana", "seminar": "Py"}), "Hi Ana of Py")

    def test_unknown_placeholder(self):
        with self.assertRaises(TemplateError):
            check_template("Hello {nmae}")

    def test_unbalanced_braces_and_empty(self):
        for bad in ("Hello {name", "", "   "):
            with self.assertRaises(TemplateError):
                check_template(bad)

    def test_missing_value(self):
        with self.assertRaises(TemplateError):
            render("{name} {venue}", {"name": "Ana", "venue": ""})

    def test_placeholders_in_keeps_order_without_repeats(self):
        self.assertEqual(placeholders_in("{name} {date} {name}"), ["name", "date"])

    def test_pretty_date(self):
        self.assertEqual(pretty_date("2026-12-05"), "December 5, 2026")
        self.assertEqual(pretty_date("someday"), "someday")


class TestPdfRenderer(unittest.TestCase):
    DATA = {"name": "Juan dela Cruz", "seminar": "Python", "date": "December 5, 2026", "venue": "AVR",
            "speaker": "Dr. X", "hours": "2 hours", "code": "CERT-0001-AAAAAA-00", "organizer": "PSU — JPCS",
            "heading": "Certificate", "body": "This certifies that {name} attended {seminar}.",
            "signatory_name": "Dr. Y", "signatory_title": "Dean", "accent_color": "#1f4e79",
            "verify_url": "http://test.local/verify/CERT-0001-AAAAAA-00"}

    def test_renders_pdf_with_qr(self):
        fetch = mock.Mock(return_value=FAKE_PNG)
        pdf = render_certificate(self.DATA, fetch_qr=fetch)
        self.assertTrue(pdf.startswith(b"%PDF"))
        fetch.assert_called_once_with(self.DATA["verify_url"])

    def test_goqr_failure_uses_local_qr(self):
        with mock.patch("services.qr_service.local_qr_png", return_value=FAKE_PNG) as local:
            pdf = render_certificate(self.DATA, fetch_qr=mock.Mock(side_effect=QRServiceError("down")))
        self.assertTrue(pdf.startswith(b"%PDF"))
        local.assert_called_once_with(self.DATA["verify_url"])

    def test_still_renders_when_both_qr_sources_fail(self):
        with mock.patch("services.qr_service.local_qr_png", side_effect=QRServiceError("x")):
            pdf = render_certificate(self.DATA, fetch_qr=mock.Mock(side_effect=QRServiceError("down")))
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_bad_template_raises(self):
        with self.assertRaises(TemplateError):
            render_certificate({**self.DATA, "body": "{oops}"}, fetch_qr=mock.Mock(return_value=FAKE_PNG))

    def test_hex_to_rgb(self):
        self.assertEqual(hex_to_rgb("#1f4e79"), (31, 78, 121))
        for bad in ("#12", "#zzzzzz"):
            with self.assertRaises(ValidationError):
                hex_to_rgb(bad)

    def test_fit_font_size_recursion(self):
        from fpdf import FPDF
        pdf = FPDF()
        pdf.add_page()
        self.assertEqual(fit_font_size(pdf, "Ana", 200, 40, 18), 40)            # base case: fits
        long_name = "Maria Cristina Concepcion Dela Cruz-Villanueva y Santos"
        shrunk = fit_font_size(pdf, long_name, 200, 40, 18)
        self.assertLess(shrunk, 40)
        self.assertGreaterEqual(shrunk, 18)
        self.assertEqual(fit_font_size(pdf, long_name * 5, 10, 40, 18), 18)      # base case: minimum

    def test_pdf_safe(self):
        self.assertEqual(pdf_safe("A — B “C”"), 'A - B "C"')
        self.assertEqual(pdf_safe("Peña"), "Peña")


class TestQrService(unittest.TestCase):
    def setUp(self):
        qr_service.clear_memory_cache()
        self.cache = Path(tempfile.mkdtemp())

    @mock.patch("services.qr_service.requests.get")
    def test_fetches_and_caches(self, get):
        get.return_value = fake_response(content=FAKE_PNG, content_type="image/png")
        self.assertEqual(qr_service.get_qr_png("hello", cache_dir=self.cache), FAKE_PNG)
        qr_service.clear_memory_cache()
        self.assertEqual(qr_service.get_qr_png("hello", cache_dir=self.cache), FAKE_PNG)  # from disk
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["timeout"], qr_service.TIMEOUT_SECONDS)

    @mock.patch("services.qr_service.requests.get", side_effect=requests.Timeout("slow"))
    def test_timeout_raises_service_error(self, _get):
        with self.assertRaises(QRServiceError):
            qr_service.get_qr_png("hello", cache_dir=self.cache)

    @mock.patch("services.qr_service.requests.get")
    def test_http_error_and_non_image(self, get):
        get.return_value = fake_response(status=503)
        with self.assertRaises(QRServiceError):
            qr_service.get_qr_png("a", cache_dir=self.cache)
        get.return_value = fake_response(content=b"<html>", content_type="text/html")
        with self.assertRaises(QRServiceError):
            qr_service.get_qr_png("b", cache_dir=self.cache)

    def test_empty_data(self):
        with self.assertRaises(QRServiceError):
            qr_service.get_qr_png("")

    def test_local_fallback_makes_png(self):
        self.assertTrue(qr_service.local_qr_png("https://x/verify/CERT")[1:4] == b"PNG")
        with self.assertRaises(QRServiceError):
            qr_service.local_qr_png("")


class TestEmailSenders(unittest.TestCase):
    MESSAGE = EmailMessage("ana@example.com", "Ana", "Subject", "<p>Hi</p>", "c.pdf", b"%PDF")

    @mock.patch("services.email_service.requests.post")
    def test_brevo_success(self, post):
        post.return_value = fake_response(json_data={"messageId": "<abc>"})
        result = BrevoEmailSender("key", "from@x.co", "Sender").send(self.MESSAGE)
        self.assertEqual(result.status, "sent")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["attachment"][0]["name"], "c.pdf")
        self.assertEqual(post.call_args.kwargs["headers"]["api-key"], "key")

    @mock.patch("services.email_service.requests.post")
    def test_brevo_failures(self, post):
        sender = BrevoEmailSender("key", "from@x.co", "Sender")
        for side_effect, text in ((requests.Timeout("t"), "timed out"),
                                  (requests.ConnectionError("c"), "unreachable")):
            post.side_effect = side_effect
            with self.assertRaisesRegex(EmailServiceError, text):
                sender.send(self.MESSAGE)
        post.side_effect = None
        post.return_value = fake_response(status=429)
        with self.assertRaisesRegex(EmailServiceError, "limit"):
            sender.send(self.MESSAGE)

    def test_brevo_needs_key(self):
        with self.assertRaises(EmailServiceError):
            BrevoEmailSender("", "", "x")

    def test_simulated_writes_outbox_and_fails_invalid_domain(self):
        outbox = Path(tempfile.mkdtemp())
        sender = SimulatedEmailSender(outbox)
        self.assertEqual(sender.send(self.MESSAGE).status, "simulated")
        self.assertEqual(len(list(outbox.glob("*.txt"))), 1)
        with self.assertRaises(EmailServiceError):
            sender.send(EmailMessage("x@mail.invalid", "X", "S", "h"))

    def test_build_sender_picks_by_config(self):
        self.assertIsInstance(build_sender({}), SimulatedEmailSender)
        self.assertIsInstance(build_sender({"EMAIL_API_KEY": "k", "EMAIL_SENDER": "a@b.co"}), BrevoEmailSender)


class TestHitPayGateway(unittest.TestCase):
    def setUp(self):
        self.gateway = HitPayGateway("sandbox-key", "salt123")

    @mock.patch("services.payment_service.requests.post")
    def test_create_checkout_uses_server_amount_and_sandbox(self, post):
        post.return_value = fake_response(json_data={"id": "req1", "url": "https://sandbox/req1", "status": "pending"})
        checkout = self.gateway.create_checkout("SRT-1", 250.0, "Fee", "a@b.co", "Ana", "https://return")
        self.assertEqual(checkout["invoice_id"], "req1")
        self.assertEqual(post.call_args.args[0], SANDBOX_API)
        self.assertEqual(post.call_args.kwargs["data"]["amount"], "250.00")
        self.assertEqual(post.call_args.kwargs["headers"]["X-BUSINESS-API-KEY"], "sandbox-key")

    @mock.patch("services.payment_service.requests.get")
    def test_get_status_and_is_paid(self, get):
        get.return_value = fake_response(json_data={
            "id": "req1", "status": "completed", "reference_number": "SRT-1",
            "payments": [{"id": "pay9", "status": "succeeded", "payment_type": "card"}]})
        status = self.gateway.get_status("req1")
        self.assertTrue(HitPayGateway.is_paid(status["status"]))
        self.assertEqual((status["method"], status["reference"]), ("CARD", "pay9"))
        self.assertFalse(HitPayGateway.is_paid("pending"))

    @mock.patch("services.payment_service.requests.post")
    def test_failures_raise_service_error(self, post):
        post.side_effect = requests.ConnectionError("down")
        with self.assertRaises(PaymentServiceError):
            self.gateway.create_checkout("SRT-1", 100, "Fee", "a@b.co", "Ana", "r")
        post.side_effect = None
        post.return_value = fake_response(status=422, json_data={"message": "The amount is invalid."})
        with self.assertRaisesRegex(PaymentServiceError, "amount is invalid"):
            self.gateway.create_checkout("SRT-1", 100, "Fee", "a@b.co", "Ana", "r")

    def test_disabled_and_bad_amount(self):
        with self.assertRaises(PaymentServiceError):
            HitPayGateway("").create_checkout("x", 100, "d", "e", "n", "r")
        with self.assertRaises(PaymentServiceError):
            self.gateway.create_checkout("x", 0, "d", "e", "n", "r")
        self.assertEqual(HitPayGateway("").mode, "off")
        self.assertEqual(self.gateway.mode, "sandbox")

    def test_webhook_signature(self):
        import hashlib
        import hmac as hmac_lib
        body = b'{"id":"req1","status":"completed"}'
        good = hmac_lib.new(b"salt123", body, hashlib.sha256).hexdigest()
        self.assertTrue(self.gateway.verify_webhook(body, good))
        self.assertFalse(self.gateway.verify_webhook(body + b" ", good))   # body changed
        self.assertFalse(self.gateway.verify_webhook(body, "wrong"))
        self.assertFalse(self.gateway.verify_webhook(body, None))
        self.assertFalse(HitPayGateway("k").verify_webhook(body, good))     # no salt configured


if __name__ == "__main__":
    unittest.main()
