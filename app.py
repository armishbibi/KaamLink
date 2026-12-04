"""KaamLink: app entry point (recruiter core, home page, blueprint wiring)."""
import importlib
import os
import secrets
from contextlib import closing

from flask import Flask, jsonify, render_template

import db
from routes_recruiter import recruiter_bp


def ensure_db_ready():
    """Create and seed the SQLite DB on first boot (needed on Render)."""
    needs_seed = not os.path.exists(db.get_db_path())
    if not needs_seed:
        try:
            with closing(db.get_connection()) as conn:
                conn.execute("SELECT 1 FROM users LIMIT 1")
        except Exception:
            needs_seed = True
    if needs_seed:
        import seed

        for name in ("main", "seed_database", "seed_all", "run", "seed"):
            fn = getattr(seed, name, None)
            if callable(fn):
                fn()
                break


ensure_db_ready()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = bool(os.environ.get("RENDER"))

app.register_blueprint(recruiter_bp)

for _module, _attr in (("routes_shop", "shop_bp"), ("routes_ussd", "ussd_bp")):
    try:
        app.register_blueprint(getattr(importlib.import_module(_module), _attr))
    except (ImportError, AttributeError):
        app.logger.info("%s not available yet; skipping", _module)


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/health")
def health():
    try:
        with closing(db.get_connection()) as conn:
            users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        return jsonify(status="ok", users=users, jobs=jobs)
    except Exception:
        return jsonify(status="error"), 500


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
