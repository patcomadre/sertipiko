"""Register, sign in and sign out (HTML forms)."""
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from errors import SertipikoError
from services import repository
from services.database import get_db

bp = Blueprint("auth", __name__)


def _safe_next(target: str | None) -> str | None:
    """Only allow redirects to our own pages (blocks open redirects)."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


def sign_in(user) -> None:
    csrf = session.get("csrf_token")
    session.clear()  # new session id after login
    if csrf:
        session["csrf_token"] = csrf
    session["user_id"] = user.id


@bp.route("/register", methods=["GET", "POST"])
def register():
    form = {"role": request.args.get("role", "participant")}
    errors = {}
    if request.method == "POST":
        form = request.form.to_dict()
        if form.get("password") != form.get("confirm_password"):
            errors["confirm_password"] = "Passwords do not match."
        else:
            try:
                user_id = repository.create_user(get_db(), form)
            except SertipikoError as exc:
                errors[getattr(exc, "field", None) or "email"] = exc.message
            else:
                sign_in(repository.get_user(get_db(), user_id))
                flash("Account created. Welcome to Sertipiko!", "success")
                return redirect(url_for("pages.dashboard"))
    return render_template("auth/register.html", form=form, errors=errors), (400 if errors else 200)


@bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        user = repository.get_user_by_email(get_db(), email) if email else None
        if user is None or not user.check_password(request.form.get("password", "")):
            error = "Wrong email or password."
        else:
            sign_in(user)
            flash(f"Signed in as {user.full_name}.", "success")
            return redirect(_safe_next(request.args.get("next")) or url_for(user.home_endpoint()))
    return render_template("auth/login.html", error=error, email=email), (401 if error else 200)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You are signed out.", "info")
    return redirect(url_for("pages.index"))


@bp.app_context_processor
def inject_user():
    return {"current_user": g.get("user")}
