"""KaamLink: recruiter signup/login and the recruiter portal."""
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from functools import wraps

from flask import (Blueprint, abort, current_app, flash, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import db
import matching

recruiter_bp = Blueprint("recruiter", __name__)

CATEGORIES = ["maid", "electrician", "plumber", "driver", "painter", "gardener", "cook"]
PAY_PERIODS = ["per day", "per job", "per hour"]
PHONE_RE = re.compile(r"^03\d{2}-\d{7}$")
MAX_PAY = 10_000_000


class _Conflict(Exception):
    """Raised inside a transaction when state changed under us."""


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---------- CSRF (applies only to this blueprint's POST routes) ----------
@recruiter_bp.before_request
def _csrf_protect():
    if request.method == "POST":
        sent = (request.form.get("csrf_token") or "").encode()
        good = (session.get("_csrf") or "").encode()
        if not good or not secrets.compare_digest(sent, good):
            abort(400)


@recruiter_bp.app_template_global("csrf_token")
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


# ---------- helpers ----------
def recruiter_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("recruiter.login"))
        if session.get("user_role") != "recruiter":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def _areas(conn):
    return conn.execute("SELECT id, city, area FROM areas ORDER BY city, area").fetchall()


def _start_session(user_id, name, role, phone):
    session.clear()
    session["user_id"] = user_id
    session["user_name"] = name
    session["user_role"] = role
    session["user_phone"] = phone


def _home_for(role):
    return "/shop/dashboard" if role == "shopkeeper" else "/recruiter/dashboard"


def _owned_job_or_abort(conn, job_id):
    job = conn.execute(
        """SELECT j.*, a.city, a.area AS area_name
           FROM jobs j JOIN areas a ON a.id = j.area_id WHERE j.id = ?""",
        (job_id,),
    ).fetchone()
    if job is None:
        abort(404)
    if job["recruiter_id"] != session["user_id"]:
        abort(403)
    return job


def _wid(d):
    return d.get("user_id") or d.get("worker_id") or d.get("id")


def _sms(conn, phone, text):
    conn.execute(
        "INSERT INTO sms_log (to_phone, message, direction, created_at) VALUES (?, ?, 'outbound', ?)",
        (phone, "[KaamLink Simulation] " + text, _now()),
    )


def _suggested_workers(conn, job, applied_ids):
    """Shared matching only. Tolerates match_workers taking a job row or an id."""
    result = None
    for arg in (job, job["id"]):
        try:
            result = matching.match_workers(arg, conn=conn)
            break
        except Exception:
            current_app.logger.warning("match_workers(%r) failed", type(arg).__name__)
    out = []
    for item in result or []:
        try:
            d = dict(item)
        except (TypeError, ValueError):
            continue
        wid = d.get("user_id") or d.get("worker_id") or d.get("id")
        if wid in applied_ids:
            continue
        out.append(d)
    return out[:10]


# ---------- auth ----------
@recruiter_bp.route("/signup", methods=["GET", "POST"])
def signup():
    errors, form = [], {}
    with closing(db.get_connection()) as conn:
        areas = _areas(conn)
        if request.method == "POST":
            form = {k: (request.form.get(k) or "").strip() for k in ("name", "phone", "area_id")}
            password = request.form.get("password") or ""
            if not 2 <= len(form["name"]) <= 60:
                errors.append("Enter your name (2 to 60 characters).")
            if not PHONE_RE.match(form["phone"]):
                errors.append("Phone must look like 0333-9123456.")
            if form["area_id"] not in {str(a["id"]) for a in areas}:
                errors.append("Choose your area.")
            if not 6 <= len(password) <= 128:
                errors.append("Password must be at least 6 characters.")
            if not errors:
                if conn.execute("SELECT 1 FROM users WHERE phone = ?", (form["phone"],)).fetchone():
                    errors.append("That phone number is already registered. Try logging in.")
            if not errors:
                try:
                    with conn:
                        cur = conn.execute(
                            """INSERT INTO users (name, phone, password_hash, role, area_id, created_at)
                               VALUES (?, ?, ?, 'recruiter', ?, ?)""",
                            (form["name"], form["phone"], generate_password_hash(password),
                             int(form["area_id"]), _now()),
                        )
                    _start_session(cur.lastrowid, form["name"], "recruiter", form["phone"])
                    flash("Welcome to KaamLink.", "success")
                    return redirect("/recruiter/dashboard")
                except sqlite3.IntegrityError:
                    errors.append("That phone number is already registered. Try logging in.")
    return render_template("signup.html", areas=areas, errors=errors, form=form)


@recruiter_bp.route("/login", methods=["GET", "POST"])
def login():
    errors, phone = [], ""
    if request.method == "POST":
        phone = (request.form.get("phone") or "").strip()
        password = request.form.get("password") or ""
        with closing(db.get_connection()) as conn:
            user = conn.execute(
                "SELECT id, name, phone, password_hash, role FROM users WHERE phone = ?", (phone,)
            ).fetchone()
        if (user and user["role"] in ("recruiter", "shopkeeper") and user["password_hash"]
                and check_password_hash(user["password_hash"], password)):
            _start_session(user["id"], user["name"], user["role"], user["phone"])
            return redirect(_home_for(user["role"]))
        errors.append("Wrong phone number or password.")
    return render_template("login.html", errors=errors, phone=phone)


@recruiter_bp.route("/logout")
def logout():
    session.clear()
    return redirect("/")


# ---------- recruiter portal ----------
@recruiter_bp.route("/recruiter/dashboard")
@recruiter_required
def dashboard():
    with closing(db.get_connection()) as conn:
        jobs = conn.execute(
            """SELECT j.*, a.city, a.area AS area_name,
                      (SELECT COUNT(*) FROM applications ap WHERE ap.job_id = j.id) AS applicant_count
               FROM jobs j JOIN areas a ON a.id = j.area_id
               WHERE j.recruiter_id = ? ORDER BY j.id DESC""",
            (session["user_id"],),
        ).fetchall()
    return render_template("recruiter_dashboard.html", jobs=jobs)


@recruiter_bp.route("/recruiter/jobs/new", methods=["GET", "POST"])
@recruiter_required
def new_job():
    errors, form = [], {"pay_period": "per day"}
    with closing(db.get_connection()) as conn:
        areas = _areas(conn)
        if request.method == "POST":
            form = {k: (request.form.get(k) or "").strip()
                    for k in ("category", "area_id", "pay", "pay_period", "duration")}
            pay = None
            if form["category"] not in CATEGORIES:
                errors.append("Choose a job category.")
            if form["area_id"] not in {str(a["id"]) for a in areas}:
                errors.append("Choose an area.")
            try:
                pay = int(form["pay"])
                if not 0 < pay <= MAX_PAY:
                    raise ValueError
            except ValueError:
                errors.append("Pay must be a whole number of rupees above 0.")
            if form["pay_period"] not in PAY_PERIODS:
                errors.append("Choose how the pay is counted.")
            if not 1 <= len(form["duration"]) <= 40:
                errors.append("Enter a duration, for example 2 days.")
            if not errors:
                with conn:
                    cur = conn.execute(
                        """INSERT INTO jobs (recruiter_id, category, area_id, pay, pay_period,
                                             duration, status, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, 'open', ?)""",
                        (session["user_id"], form["category"], int(form["area_id"]), pay,
                         form["pay_period"], form["duration"], _now()),
                    )
                flash("Job posted.", "success")
                return redirect(url_for("recruiter.job_detail", job_id=cur.lastrowid))
    return render_template("recruiter_new_job.html", areas=areas, errors=errors, form=form,
                           categories=CATEGORIES, pay_periods=PAY_PERIODS)


@recruiter_bp.route("/recruiter/jobs/<int:job_id>")
@recruiter_required
def job_detail(job_id):
    with closing(db.get_connection()) as conn:
        job = _owned_job_or_abort(conn, job_id)
        applicants = conn.execute(
            """SELECT ap.id AS app_id, ap.status, ap.applied_at,
                      u.id AS worker_id, u.name, u.phone,
                      wp.skill, wp.experience_years, wp.expected_pay, wp.shop_id,
                      shop.name AS shop_name,
                      (SELECT ROUND(AVG(r.rating), 1) FROM reviews r WHERE r.worker_id = u.id) AS avg_rating,
                      (SELECT COUNT(*) FROM reviews r WHERE r.worker_id = u.id) AS review_count
               FROM applications ap
               JOIN users u ON u.id = ap.worker_id
               LEFT JOIN worker_profiles wp ON wp.user_id = u.id
               LEFT JOIN users shop ON shop.id = wp.shop_id
               WHERE ap.job_id = ?
               ORDER BY CASE ap.status WHEN 'accepted' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END,
                        ap.applied_at""",
            (job_id,),
        ).fetchall()
        suggested = []
        if job["status"] == "open":
            suggested = _suggested_workers(conn, job, {a["worker_id"] for a in applicants})
        invited = set()
        if suggested:
            ids = [_wid(d) for d in suggested]
            marks = ",".join("?" * len(ids))
            rows = conn.execute(
                "SELECT DISTINCT u.id FROM users u JOIN sms_log s ON s.to_phone = u.phone "
                "WHERE u.id IN (" + marks + ") AND s.message LIKE ?",
                ids + ["%(Ref J{})%".format(job_id)],
            ).fetchall()
            invited = {r["id"] for r in rows}
        review = conn.execute(
            "SELECT rating, comment FROM reviews WHERE job_id = ? AND reviewer_id = ?",
            (job_id, session["user_id"]),
        ).fetchone()
    return render_template("recruiter_job_detail.html", job=job, applicants=applicants,
                           suggested=suggested, invited=invited, review=review)


@recruiter_bp.route("/recruiter/jobs/<int:job_id>/invite/<int:worker_id>", methods=["POST"])
@recruiter_required
def invite_worker(job_id, worker_id):
    with closing(db.get_connection()) as conn:
        job = _owned_job_or_abort(conn, job_id)
        back = redirect(url_for("recruiter.job_detail", job_id=job_id))
        if job["status"] != "open":
            flash("Invites can only be sent for open jobs.", "error")
            return back
        applied = {r["worker_id"] for r in conn.execute(
            "SELECT worker_id FROM applications WHERE job_id = ?", (job_id,))}
        if worker_id not in {_wid(d) for d in _suggested_workers(conn, job, applied)}:
            abort(403)  # only suggested matches can be invited
        worker = conn.execute(
            "SELECT name, phone FROM users WHERE id = ? AND role = 'worker'", (worker_id,)).fetchone()
        if worker is None:
            abort(404)
        ref = "(Ref J{})".format(job_id)
        if conn.execute("SELECT 1 FROM sms_log WHERE to_phone = ? AND message LIKE ?",
                        (worker["phone"], "%" + ref + "%")).fetchone():
            flash("{} has already been invited to this job.".format(worker["name"]), "error")
            return back
        with conn:
            _sms(conn, worker["phone"],
                 "Hello {}, {} has a {} job in {}, {}: Rs {:,} {} for {}. "
                 "Dial *786# and choose Find jobs to apply. {}"
                 .format(worker["name"], session["user_name"], job["category"], job["area_name"],
                         job["city"], job["pay"], job["pay_period"], job["duration"], ref))
    flash("Invitation sent to {} (simulated SMS).".format(worker["name"]), "success")
    return back


@recruiter_bp.route("/recruiter/applications/<int:app_id>/accept", methods=["POST"])
@recruiter_required
def accept_application(app_id):
    with closing(db.get_connection()) as conn:
        row = conn.execute(
            """SELECT ap.job_id, ap.worker_id, ap.status AS app_status,
                      j.recruiter_id, j.status AS job_status, j.category, j.pay, j.pay_period,
                      a.city, a.area AS area_name
               FROM applications ap
               JOIN jobs j ON j.id = ap.job_id
               JOIN areas a ON a.id = j.area_id
               WHERE ap.id = ?""",
            (app_id,),
        ).fetchone()
        if row is None:
            abort(404)
        if row["recruiter_id"] != session["user_id"]:
            abort(403)
        back = redirect(url_for("recruiter.job_detail", job_id=row["job_id"]))
        if row["job_status"] != "open" or row["app_status"] != "pending":
            flash("This application can't be accepted any more.", "error")
            return back
        worker = conn.execute("SELECT name, phone FROM users WHERE id = ?", (row["worker_id"],)).fetchone()
        try:
            with conn:
                if conn.execute("UPDATE jobs SET status = 'filled' WHERE id = ? AND status = 'open'",
                                (row["job_id"],)).rowcount != 1:
                    raise _Conflict()
                if conn.execute("UPDATE applications SET status = 'accepted' WHERE id = ? AND status = 'pending'",
                                (app_id,)).rowcount != 1:
                    raise _Conflict()
                conn.execute("UPDATE applications SET status = 'rejected' WHERE job_id = ? AND id != ? AND status = 'pending'",
                             (row["job_id"], app_id))
                conn.execute("UPDATE worker_profiles SET availability = 'busy' WHERE user_id = ?",
                             (row["worker_id"],))
                _sms(conn, worker["phone"],
                     "Good news {}! {} ({}) accepted you for a {} job in {}, {}. Pay: Rs {:,} {}. Please call to confirm."
                     .format(worker["name"], session["user_name"], session["user_phone"],
                             row["category"], row["area_name"], row["city"], row["pay"], row["pay_period"]))
        except _Conflict:
            flash("Someone else was accepted first. Please check the job again.", "error")
            return back
    flash("Worker accepted. They have been sent a simulated SMS.", "success")
    return back


@recruiter_bp.route("/recruiter/applications/<int:app_id>/reject", methods=["POST"])
@recruiter_required
def reject_application(app_id):
    with closing(db.get_connection()) as conn:
        row = conn.execute(
            """SELECT ap.job_id, ap.status AS app_status, j.recruiter_id
               FROM applications ap JOIN jobs j ON j.id = ap.job_id WHERE ap.id = ?""",
            (app_id,),
        ).fetchone()
        if row is None:
            abort(404)
        if row["recruiter_id"] != session["user_id"]:
            abort(403)
        if row["app_status"] == "pending":
            with conn:
                conn.execute("UPDATE applications SET status = 'rejected' WHERE id = ? AND status = 'pending'",
                             (app_id,))
            flash("Application rejected.", "success")
        else:
            flash("This application was already decided.", "error")
    return redirect(url_for("recruiter.job_detail", job_id=row["job_id"]))


@recruiter_bp.route("/recruiter/jobs/<int:job_id>/done", methods=["POST"])
@recruiter_required
def mark_done(job_id):
    with closing(db.get_connection()) as conn:
        job = _owned_job_or_abort(conn, job_id)
        back = redirect(url_for("recruiter.job_detail", job_id=job_id))
        if job["status"] != "filled":
            flash("Only a filled job can be marked done.", "error")
            return back
        try:
            rating = int(request.form.get("rating", ""))
            if not 1 <= rating <= 5:
                raise ValueError
        except ValueError:
            flash("Choose a rating from 1 to 5.", "error")
            return back
        comment = (request.form.get("comment") or "").strip()
        if len(comment) > 200:
            flash("Keep the comment under 200 characters.", "error")
            return back
        worker = conn.execute(
            """SELECT u.id, u.name, u.phone FROM applications ap
               JOIN users u ON u.id = ap.worker_id
               WHERE ap.job_id = ? AND ap.status = 'accepted'""",
            (job_id,),
        ).fetchone()
        if worker is None:
            flash("No accepted worker found for this job.", "error")
            return back
        try:
            with conn:
                conn.execute(
                    """INSERT INTO reviews (job_id, reviewer_id, worker_id, rating, comment, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (job_id, session["user_id"], worker["id"], rating, comment or None, _now()),
                )
                if conn.execute("UPDATE jobs SET status = 'done' WHERE id = ? AND status = 'filled'",
                                (job_id,)).rowcount != 1:
                    raise _Conflict()
                conn.execute("UPDATE worker_profiles SET availability = 'available' WHERE user_id = ?",
                             (worker["id"],))
                _sms(conn, worker["phone"],
                     "Job complete: {} for {}. You were rated {}/5. Thank you for your work."
                     .format(job["category"], session["user_name"], rating))
        except (sqlite3.IntegrityError, _Conflict):
            flash("This job was already completed or rated.", "error")
            return back
    flash("Job marked done and worker rated.", "success")
    return back
