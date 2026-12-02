"""Unit tests. Run with: python -m unittest discover -s tests -v"""
import os

# Real accounts use scrypt (slow on purpose). Tests create users in every
# setUp, so they use a cheap PBKDF2 setting to keep the suite fast.
os.environ.setdefault("PASSWORD_HASH_METHOD", "pbkdf2:sha256:1000")
