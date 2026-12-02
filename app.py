"""Sertipiko - Seminar Certificate Generator and Mail-Merge Automation.

Run locally:   python app.py        (or: flask --app app run --debug)
Production:    gunicorn "app:create_app()"
"""
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from config import Config
from services import database
from web import api, auth, pages
from web.security import check_csrf, csrf_token, load_user


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    # Create tables, and seed sample data when the database is empty.
    conn = database.connect(app.config["DATABASE"])
    try:
        database.init_db(conn)
        if app.config["AUTO_SEED"] and not app.config["TESTING"] and database.count_rows(conn, "users") == 0:
            from scripts.seed import seed
            seed(conn, base_url=app.config["APP_BASE_URL"] or "http://127.0.0.1:5000")
    finally:
        conn.close()

    app.teardown_appcontext(database.close_db)
    app.before_request(load_user)
    app.before_request(check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token

    app.register_blueprint(auth.bp)
    app.register_blueprint(pages.bp)
    app.register_blueprint(api.bp)

    @app.template_filter("peso")
    def peso(value) -> str:
        return f"₱{float(value or 0):,.2f}"

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.description or exc.name), exc.code
        return render_template("error.html", error=exc), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        app.logger.exception("Unhandled error")
        if request.path.startswith("/api/"):
            return jsonify(error="Something went wrong on our side."), 500
        return render_template("error.html", error=None), 500

    return app


if __name__ == "__main__":
    import os

    # PORT can be changed when 5000 is taken (Windows sometimes reserves it).
    create_app().run(debug=True, port=int(os.getenv("PORT", "5000")))
