"""Application settings, read from environment variables (.env locally)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Default settings. Values come from .env; see .env.example."""

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    # DATABASE_URL (postgresql://...) = hosted PostgreSQL that survives restarts.
    # Otherwise a local SQLite file.
    DATABASE = (os.getenv("DATABASE_URL", "").strip()
                or os.getenv("DATABASE_PATH", str(BASE_DIR / "instance" / "sertipiko.db")))
    # Public address used inside QR codes and emails, e.g. https://sertipiko.onrender.com
    APP_BASE_URL = os.getenv("APP_BASE_URL", "").rstrip("/")
    CERT_OUTPUT_DIR = os.getenv(
        "CERT_OUTPUT_DIR", str(BASE_DIR / "data" / "processed" / "certificates")
    )
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB upload limit for CSV files
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # Email delivery (Brevo free tier). Blank key = simulated delivery.
    EMAIL_API_KEY = os.getenv("EMAIL_API_KEY", "").strip()
    EMAIL_SENDER = os.getenv("EMAIL_SENDER", "")
    EMAIL_SENDER_NAME = os.getenv("EMAIL_SENDER_NAME", "Sertipiko Certificates")

    # HitPay SANDBOX. Blank key = online payment is switched off (Inactive).
    HITPAY_API_KEY = os.getenv("HITPAY_API_KEY", "").strip()
    HITPAY_WEBHOOK_SALT = os.getenv("HITPAY_WEBHOOK_SALT", "").strip()
    HITPAY_CURRENCY = os.getenv("HITPAY_CURRENCY", "PHP")

    # Seed the sample data automatically when the database is empty (Render
    # free plan has no permanent disk, so the SQLite file resets on redeploy).
    AUTO_SEED = os.getenv("AUTO_SEED", "1") == "1"
    TESTING = False
