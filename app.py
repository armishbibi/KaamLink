"""
KaamLink — Stage 2 Entry Point
Minimal Flask application with / and /health routes.
Designed for Render/Railway free-tier deployment (ephemeral disk safe).
"""

import os
import sqlite3
import threading
from flask import Flask, jsonify
from db import get_connection, get_db_path
from seed import seed

app = Flask(__name__)

# Never hardcode secrets: read from env var, fall back to ephemeral random key for local dev
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32).hex()

# Guard DB initialization against concurrent thread startup under Gunicorn (--threads 4)
_db_init_lock = threading.Lock()


def ensure_db_ready() -> None:
    """
    Guarantee the SQLite database exists and is populated before serving traffic.
    Loophole fixes:
    - Render free tier uses an ephemeral disk, so the DB resets on every redeploy/restart.
    - Never wipes an already-populated DB; only seeds if missing or empty/uninitialized.
    - Creates parent directory if DATABASE_PATH points to a custom folder.
    """
    with _db_init_lock:
        db_path = get_db_path()
        parent_dir = os.path.dirname(os.path.abspath(db_path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        if not os.path.exists(db_path):
            seed()
            return

        try:
            with get_connection() as conn:
                # Confirm core tables exist and contain seeded data
                user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                if user_count == 0:
                    seed()
        except sqlite3.OperationalError:
            # DB file exists but schema is missing/incomplete
            seed()


ensure_db_ready()


@app.route("/", methods=["GET"])
def home():
    """Minimal landing page with mandatory Simulation transparency notice."""
    return (
        "<!doctype html>"
        "<html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>KaamLink — Jugaad 2.0</title></head><body>"
        "<h1>KaamLink — Jugaad 2.0</h1>"
        "<p>Deployment active. <strong>Note:</strong> USSD and SMS features run in "
        "<strong>Simulation</strong> mode (no live telecom gateway).</p>"
        "<p><a href='/health'>Check /health</a></p>"
        "</body></html>"
    ), 200


@app.route("/health", methods=["GET"])
def health():
    """Health check endpoint used by Render/Railway and QA verification."""
    try:
        with get_connection() as conn:
            users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            jobs_count = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        return jsonify(
            {
                "status": "ok",
                "service": "kaamlink",
                "database": "connected",
                "users": users_count,
                "jobs": jobs_count,
            }
        ), 200
    except sqlite3.Error:
        # Avoid leaking internal file paths or stack traces in API responses
        return jsonify({"status": "error", "database": "unavailable"}), 500


if __name__ == "__main__":
    # Safe PORT parsing in case an environment sets an empty or invalid PORT value
    try:
        port = int(os.environ.get("PORT", "5000"))
    except ValueError:
        port = 5000
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=port, debug=debug)