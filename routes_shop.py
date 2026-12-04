"""Shopkeeper portal for KaamLink (Blueprint: shop_bp).

Register in app.py (Armish owns it):
    from routes_shop import shop_bp
    app.register_blueprint(shop_bp)
"""
import re
import sqlite3
from functools import wraps

from flask import (Blueprint, abort, flash, redirect, render_template,
                   request, session)

import db
import matching

shop_bp = Blueprint("shop", __name__)

SKILLS = ["maid", "electrician", "plumber", "driver", "painter", "gardener", "cook"]
AVAILABILITY = ["available", "busy"]
PHONE_RE = re.compile(r"^03\d{2}-\d{7}$")


def _conn():
    conn = db.get_connection()
    conn.row_factory = sqlite3.Row
    return conn


def shop_required(view):
    """Anonymous -> /login, logged in but not a shopkeeper -> 403."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect("/login")
        if session.get("user_role") != "shopkeeper":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def _get_shop(conn):
    return conn.execute(
        """SELECT u.id, u.name, u.phone, u.area_id, a.city, a.area
           FROM users u LEFT JOIN areas a ON a.id = u.area_id
           WHERE u.id = ? AND u.role = 'shopkeeper'""",
        (session["user_id"],),
    ).fetchone()


@shop_bp.route("/shop/dashboard")
@shop_required
def dashboard():
    conn = _conn()
    try:
        shop = _get_shop(conn)
        if shop is None:
            abort(403)

        rows = conn.execute(
            """SELECT u.id, u.name, u.phone, a.city, a.area,
                      wp.skill, wp.experience_years, wp.expected_pay, wp.availability,
                      (SELECT ROUND(AVG(r.rating), 1) FROM reviews r WHERE r.worker_id = u.id) AS avg_rating,
                      (SELECT COUNT(*) FROM reviews r WHERE r.worker_id = u.id) AS review_count
               FROM worker_profiles wp
               JOIN users u ON u.id = wp.user_id
               LEFT JOIN areas a ON a.id = u.area_id
               WHERE wp.shop_id = ?
               ORDER BY u.name""",
            (session["user_id"],),
        ).fetchall()

        workers = []
        for r in rows:
            w = dict(r)
            w["match_count"] = len(matching.match_jobs(w["id"], conn=conn))
            workers.append(w)
    finally:
        conn.close()

    return render_template("shop_dashboard.html", shop=shop, workers=workers)


@shop_bp.route("/shop/register-worker", methods=["GET", "POST"])
@shop_required
def register_worker():
    conn = _conn()
    try:
        shop = _get_shop(conn)
        if shop is None:
            abort(403)
        areas = conn.execute("SELECT id, city, area FROM areas ORDER BY city, area").fetchall()
        valid_area_ids = {a["id"] for a in areas}

        form = {
            "name": "", "phone": "", "area_id": str(shop["area_id"] or ""),
            "skill": SKILLS[0], "experience_years": "0", "expected_pay": "",
            "availability": "available",
        }

        if request.method == "POST":
            for key in form:
                form[key] = (request.form.get(key) or "").strip()

            errors = []
            if len(form["name"]) < 2:
                errors.append("Enter the worker's name.")
            if not PHONE_RE.match(form["phone"]):
                errors.append("Phone must look like 03XX-XXXXXXX (for example 0312-3456789).")
            try:
                area_id = int(form["area_id"])
                if area_id not in valid_area_ids:
                    raise ValueError
            except ValueError:
                errors.append("Choose a valid area.")
                area_id = None
            if form["skill"] not in SKILLS:
                errors.append("Choose a skill from the list.")
            try:
                experience = int(form["experience_years"])
                if experience < 0:
                    raise ValueError
            except ValueError:
                errors.append("Experience must be 0 or more years.")
                experience = None
            try:
                pay = int(form["expected_pay"])
                if pay <= 0:
                    raise ValueError
            except ValueError:
                errors.append("Expected daily pay must be more than 0 PKR.")
                pay = None
            if form["availability"] not in AVAILABILITY:
                errors.append("Choose an availability.")

            if not errors and conn.execute(
                "SELECT 1 FROM users WHERE phone = ?", (form["phone"],)
            ).fetchone():
                errors.append("This phone number is already registered. Check the number or ask the worker to dial *786#.")

            if not errors:
                try:
                    cur = conn.execute(
                        "INSERT INTO users (name, phone, password_hash, role, area_id) "
                        "VALUES (?, ?, NULL, 'worker', ?)",
                        (form["name"], form["phone"], area_id),
                    )
                    worker_id = cur.lastrowid
                    conn.execute(
                        "INSERT INTO worker_profiles "
                        "(user_id, skill, experience_years, expected_pay, availability, registered_via, shop_id) "
                        "VALUES (?, ?, ?, ?, ?, 'shop', ?)",
                        (worker_id, form["skill"], experience, pay,
                         form["availability"], session["user_id"]),
                    )
                    sms = (
                        f"[KaamLink Simulation] Salam {form['name']}, you are registered and "
                        f"Shop Verified by {shop['name']}. Dial *786# to find jobs near you."
                    )
                    conn.execute(
                        "INSERT INTO sms_log (to_phone, message, direction) VALUES (?, ?, 'outbound')",
                        (form["phone"], sms),
                    )
                    conn.commit()
                except sqlite3.IntegrityError:
                    conn.rollback()
                    errors.append("This phone number is already registered.")
                else:
                    flash(f"{form['name']} is registered and Shop Verified. A welcome SMS was added to the simulated inbox.", "success")
                    return redirect("/shop/dashboard")

            for e in errors:
                flash(e, "error")
    finally:
        conn.close()

    return render_template("shop_register_worker.html", shop=shop, areas=areas,
                           skills=SKILLS, availability=AVAILABILITY, form=form)


@shop_bp.route("/shop/workers/<int:worker_id>/toggle", methods=["POST"])
@shop_required
def toggle_availability(worker_id):
    conn = _conn()
    try:
        row = conn.execute(
            """SELECT wp.availability, wp.shop_id, u.name
               FROM worker_profiles wp JOIN users u ON u.id = wp.user_id
               WHERE wp.user_id = ?""",
            (worker_id,),
        ).fetchone()
        if row is None or row["shop_id"] != session["user_id"]:
            abort(403)

        new_status = "busy" if row["availability"] == "available" else "available"
        conn.execute("UPDATE worker_profiles SET availability = ? WHERE user_id = ?",
                     (new_status, worker_id))
        conn.commit()
        flash(f"{row['name']} is now marked {new_status}.", "success")
    finally:
        conn.close()
    return redirect("/shop/dashboard")
