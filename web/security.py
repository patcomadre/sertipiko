"""Sign-in session, role checks and CSRF protection for forms."""
import secrets
from functools import wraps

from flask import abort, flash, g, jsonify, redirect, request, session, url_for

from services import repository
from services.database import get_db

CSRF_EXEMPT_PATHS = {"/api/payments/xendit/webhook"}


def load_user() -> None:
    """Runs before every request: puts the signed-in user (or None) on g."""
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = repository.get_user(get_db(), user_id)
        if g.user is None:
            session.clear()


def is_api_request() -> bool:
    return request.path.startswith("/api/")


def login_required(role: str | None = None):
    """Decorator: the user must be signed in, and have `role` if given."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.get("user") is None:
                if is_api_request():
                    return jsonify(error="Sign in first."), 401
                flash("Please sign in to continue.", "info")
                return redirect(url_for("auth.login", next=request.path))
            if role is not None and g.user.role != role:
                if is_api_request():
                    return jsonify(error=f"Only {role}s can do this."), 403
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    """Block cross-site form posts.

    - HTML forms must send the hidden csrf_token field.
    - API calls must send JSON (browsers cannot send cross-site JSON without
      CORS approval) or an X-CSRF-Token header.
    """
    if request.method in ("GET", "HEAD", "OPTIONS") or request.path in CSRF_EXEMPT_PATHS:
        return None
    expected = session.get("csrf_token", "")
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    if expected and sent and secrets.compare_digest(expected, sent):
        return None
    if is_api_request():
        if request.method == "DELETE" or request.is_json:
            return None
        return jsonify(error="Send JSON (Content-Type: application/json) or an X-CSRF-Token header."), 400
    abort(400, description="The form expired. Go back, refresh the page and try again.")
