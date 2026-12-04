"""
KaamLink — USSD keypad simulator and simulated SMS inbox.
SIMULATION ONLY: nothing here talks to a real telecom gateway.
"""

import json
import re
import sqlite3

from flask import Blueprint, jsonify, make_response, redirect, render_template, request, url_for

import matching
from db import get_connection

ussd_bp = Blueprint("ussd", __name__)

DIAL_CODE = "*786#"
END_COMMAND = "__end__"  # sent by the "End Session" button
MENU_WORDS = {DIAL_CODE, "menu", "start", "مینو"}  # SMS words that open the main menu
SKILLS = ["maid", "electrician", "plumber", "driver", "painter", "gardener", "cook"]
PHONE_RE = re.compile(r"03[0-9]{2}-[0-9]{7}")
SESSION_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
NUMBER_RE = re.compile(r"[0-9]{1,7}")
SMS_PREFIX = "[KaamLink Simulation]"
PERIODS = {"per day": "/day", "per job": "/job", "per hour": "/hr"}
LANGUAGES = ["en", "ur"]  # menu order: 1. English, 2. Urdu

# schema.sql is shared and unchanged, so this module keeps its own small table.
LANGUAGE_TABLE = """
CREATE TABLE IF NOT EXISTS worker_language (
    user_id INTEGER PRIMARY KEY,
    language TEXT NOT NULL CHECK(language IN ('en', 'ur')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
)
"""

# The language choice is the only screen shown in both languages.
CHOOSE_LANGUAGE = "Choose language / زبان منتخب کریں\n1. English\n2. اردو\n0. Cancel / منسوخ"

TEXT = {
    "en": {
        "welcome": "Welcome to KaamLink\n1. Register as Worker\n0. Exit",
        "goodbye_new": "Goodbye.",
        "restart": "Send MENU to start again.",
        "back": "0. Back",
        "cancel": "0. Cancel",
        "verified": "[Shop Verified]",
        "menu": "1. Find Jobs\n2. My Applications\n3. Toggle Availability\n4. My Profile & Rating\n5. Change Language\n0. Exit",
        "bye": "Thank you for using KaamLink. Goodbye.",
        "busy": "You are BUSY.\nSwitch to AVAILABLE first\n(Main menu option 3).",
        "no_jobs": "No open jobs for your skill in your area right now.\nPlease try again later.",
        "apply_prompt": "Reply number to Apply:",
        "applied_mark": " (applied)",
        "gone": "Sorry, this job is no longer available for you.",
        "duplicate": "You have already applied for this job.\nCheck My Applications.",
        "sent": "Application sent!\nStatus: pending.\nConfirmation SMS added to demo inbox.",
        "sms_applied": "Your application has been sent: {job} job, {place} ({pay}, {duration}). Status: pending.",
        "no_apps": "You have no applications yet.",
        "apps_title": "My Applications:",
        "now": "Availability is now: {value}",
        "profile": "{name}\nSkill: {skill}\nArea: {place}\nExpected pay: PKR {pay}/day\nExperience: {years} yr\nShop Verified: {verified}\nRating: {rating}",
        "yes": "Yes",
        "no": "No",
        "rating": "{avg}/5 (reviews: {total})",
        "no_rating": "No reviews yet",
        "language_set": "Language changed to English.",
        "ask_name": "Enter your full name:\n(0 to cancel)",
        "ask_area": "Select your area:",
        "ask_skill": "Select your skill:",
        "ask_pay": "Expected daily pay in PKR:\n(e.g. 1500, or 0 to cancel)",
        "ask_exp": "Experience in years:\n(0 if new)",
        "cancelled": "Registration cancelled.",
        "exists": "Could not register: this number may already exist.\nDial {code} again.",
        "sms_welcome": "Welcome {name}! You are registered as a worker ({skill}). Dial {code} to find jobs.",
        "registered": "Registration complete!\nWelcome SMS added to demo inbox.\nDial {code} to find jobs.",
        "not_worker": "This number is not a worker account.\nUSSD menu is for workers only.",
        "ended": "Session ended.",
        "no_session": "No active session.\nDial {code} to start.",
        "no_account": "Account not found.\nDial {code} again.",
        "invalid": "Invalid input. Try again.",
    },
    "ur": {
        "welcome": "کام لنک میں خوش آمدید\n1. بطور ورکر رجسٹر کریں\n0. باہر نکلیں",
        "goodbye_new": "خدا حافظ۔",
        "restart": "دوبارہ شروع کرنے کے لیے MENU بھیجیں۔",
        "back": "0. واپس",
        "cancel": "0. منسوخ",
        "verified": "[دکان سے تصدیق شدہ]",
        "menu": "1. کام تلاش کریں\n2. میری درخواستیں\n3. دستیابی تبدیل کریں\n4. میری پروفائل اور ریٹنگ\n5. زبان تبدیل کریں\n0. باہر نکلیں",
        "bye": "کام لنک استعمال کرنے کا شکریہ۔ خدا حافظ۔",
        "busy": "آپ ابھی مصروف ہیں۔\nپہلے خود کو دستیاب کریں\n(مین مینو میں نمبر 3)۔",
        "no_jobs": "اس وقت آپ کے علاقے میں آپ کے ہنر کا کوئی کام نہیں۔\nبعد میں دوبارہ دیکھیں۔",
        "apply_prompt": "درخواست کے لیے نمبر بھیجیں:",
        "applied_mark": " (درخواست دی جا چکی)",
        "gone": "معذرت، یہ کام اب آپ کے لیے دستیاب نہیں۔",
        "duplicate": "آپ اس کام کے لیے پہلے ہی درخواست دے چکے ہیں۔\nمیری درخواستیں دیکھیں۔",
        "sent": "درخواست بھیج دی گئی!\nحالت: زیر غور\nتصدیقی پیغام ڈیمو ان باکس میں ہے۔",
        "sms_applied": "آپ کی درخواست بھیج دی گئی ہے: {job} کا کام، {place} ({pay}، {duration})۔ حالت: زیر غور۔",
        "no_apps": "آپ نے ابھی کوئی درخواست نہیں دی۔",
        "apps_title": "میری درخواستیں:",
        "now": "اب آپ کی حالت: {value}",
        "profile": "{name}\nہنر: {skill}\nعلاقہ: {place}\nمطلوبہ اجرت: {pay} روپے روزانہ\nتجربہ: {years} سال\nدکان سے تصدیق: {verified}\nریٹنگ: {rating}",
        "yes": "ہاں",
        "no": "نہیں",
        "rating": "5 میں سے {avg} (آراء: {total})",
        "no_rating": "ابھی کوئی رائے نہیں",
        "language_set": "زبان اردو کر دی گئی ہے۔",
        "ask_name": "اپنا پورا نام لکھیں:\n(منسوخ کرنے کے لیے 0)",
        "ask_area": "اپنا علاقہ منتخب کریں:",
        "ask_skill": "اپنا ہنر منتخب کریں:",
        "ask_pay": "روزانہ مطلوبہ اجرت (روپے):\n(مثلاً 1500، منسوخ کے لیے 0)",
        "ask_exp": "تجربہ کتنے سال کا ہے؟\n(نئے ہیں تو 0)",
        "cancelled": "رجسٹریشن منسوخ کر دی گئی۔",
        "exists": "رجسٹریشن نہیں ہو سکی: شاید یہ نمبر پہلے سے موجود ہے۔\nدوبارہ {code} ڈائل کریں۔",
        "sms_welcome": "خوش آمدید {name}! آپ بطور ورکر رجسٹر ہو گئے ہیں (ہنر: {skill})۔ کام دیکھنے کے لیے {code} ڈائل کریں۔",
        "registered": "رجسٹریشن مکمل ہو گئی!\nخوش آمدید کا پیغام ڈیمو ان باکس میں ہے۔\nکام دیکھنے کے لیے {code} ڈائل کریں۔",
        "not_worker": "یہ نمبر ورکر کا اکاؤنٹ نہیں ہے۔\nیہ مینو صرف ورکرز کے لیے ہے۔",
        "ended": "سیشن ختم ہو گیا۔",
        "no_session": "کوئی سیشن جاری نہیں۔\nشروع کرنے کے لیے {code} ڈائل کریں۔",
        "no_account": "اکاؤنٹ نہیں ملا۔\nدوبارہ {code} ڈائل کریں۔",
        "invalid": "غلط جواب۔ دوبارہ کوشش کریں۔",
    },
}

URDU = {
    "maid": "گھریلو ملازمہ", "electrician": "الیکٹریشن", "plumber": "پلمبر", "driver": "ڈرائیور",
    "painter": "پینٹر", "gardener": "مالی", "cook": "باورچی",
    "Topi": "ٹوپی", "Swabi": "صوابی", "Islamabad": "اسلام آباد",
    "Topi Bazaar": "ٹوپی بازار", "GIKI Road": "جی آئی کے روڈ", "Swabi City": "صوابی شہر",
    "Zaida": "زیدہ", "G-11": "جی-11", "F-10": "ایف-10",
    "available": "دستیاب", "busy": "مصروف",
    "pending": "زیر غور", "accepted": "منظور", "rejected": "مسترد",
}
URDU_NAMES = {
    "Gulshan Bibi": "گلشن بی بی", "Shazia Begum": "شازیہ بیگم", "Noreen Bibi": "نورین بی بی",
    "Kamran Khan": "کامران خان", "Irfan Ullah": "عرفان اللہ", "Waseem Ahmad": "وسیم احمد",
    "Zafar Iqbal": "ظفر اقبال", "Sajid Ali": "ساجد علی", "Noman Shah": "نعمان شاہ",
    "Imran Yousaf": "عمران یوسف", "Faisal Mehmood": "فیصل محمود", "Rukhsana Bibi": "رخسانہ بی بی",
    "Asif Javed": "آصف جاوید", "Rashid Minhas": "راشد منہاس", "Nadia Parveen": "نادیہ پروین",
    "Ayesha Bibi": "عائشہ بی بی", "Tariq Mahmood": "طارق محمود", "Sana Farooq": "ثنا فاروق",
}
URDU_PAY = {"per day": "روزانہ", "per job": "فی کام", "per hour": "فی گھنٹہ"}
URDU_UNITS = {"hour": ("گھنٹہ", "گھنٹے"), "day": ("دن", "دن"), "week": ("ہفتہ", "ہفتے"), "month": ("مہینہ", "مہینے")}


# ---------- small helpers ----------

def to_number(text):
    return int(text) if NUMBER_RE.fullmatch(text) else None


def pick(text, items):
    """Return the item for a 1-based menu choice, or None."""
    n = to_number(text)
    return items[n - 1] if n is not None and 1 <= n <= len(items) else None


def ltr(text):
    """Keep dial codes and phone numbers in left-to-right order inside Urdu text."""
    return f"\u2066{text}\u2069"


def code(lang):
    return ltr(DIAL_CODE) if lang == "ur" else DIAL_CODE


def word(lang, value):
    """Translate a stored value (skill, area, status); unknown values stay as written."""
    return URDU.get(value, value) if lang == "ur" else value


def label(lang, value):
    return URDU.get(value, value) if lang == "ur" else value.title()


def person(lang, name):
    return URDU_NAMES.get(name, name) if lang == "ur" else name


def place(lang, area, city):
    return f"{word(lang, area)}{'،' if lang == 'ur' else ','} {word(lang, city)}"


def money(lang, pay, period):
    if lang == "ur":
        return f"{pay} روپے {URDU_PAY.get(period, '')}".strip()
    return f"PKR {pay}{PERIODS.get(period, '')}"


def span(lang, duration):
    """Translate simple durations such as '2 days'; other free text stays as written."""
    match = re.fullmatch(r"\s*([0-9]+)\s*(hour|day|week|month)s?\s*", duration, re.IGNORECASE)
    if lang != "ur" or not match:
        return duration
    count, unit = int(match[1]), match[2].lower()
    return f"{count} {URDU_UNITS[unit][0 if count == 1 else 1]}"


def get_language(conn, phone):
    row = conn.execute(
        "SELECT wl.language FROM worker_language wl JOIN users u ON u.id = wl.user_id WHERE u.phone = ?",
        (phone,),
    ).fetchone()
    return row["language"] if row else "en"


def set_language(conn, user_id, lang):
    conn.execute(
        "INSERT INTO worker_language (user_id, language) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET language = excluded.language",
        (user_id, lang),
    )


def open_db():
    conn = get_connection()
    conn.execute(LANGUAGE_TABLE)
    conn.commit()
    return conn


def log_sms(conn, phone, text):
    conn.execute(
        "INSERT INTO sms_log (to_phone, message, direction) VALUES (?, ?, 'outbound')",
        (phone, f"{SMS_PREFIX} {text}"),
    )


def get_user(conn, phone):
    return conn.execute(
        """
        SELECT u.id, u.name, u.phone, u.role, u.area_id, a.area, a.city,
               wp.skill, wp.experience_years, wp.expected_pay,
               wp.availability, wp.shop_id,
               COALESCE(wl.language, 'en') AS language, wl.language AS saved_language
        FROM users u
        LEFT JOIN worker_language wl ON wl.user_id = u.id
        JOIN areas a ON a.id = u.area_id
        LEFT JOIN worker_profiles wp ON wp.user_id = u.id
        WHERE u.phone = ?
        """,
        (phone,),
    ).fetchone()


def list_areas(conn):
    return conn.execute("SELECT id, city, area FROM areas ORDER BY id").fetchall()


# Every screen function returns (state, message, data).
# state None means the session is over.

def end(message):
    return None, message, {}


def info(lang, message):
    return "info", f"{message}\n{TEXT[lang]['back']}", {}


# ---------- screens ----------

def choose_first():
    return "reg_lang", CHOOSE_LANGUAGE, {}


def welcome(lang):
    return "welcome", TEXT[lang]["welcome"], {"lang": lang}


def main_menu(user, notice=""):
    lang = user["language"]
    badge = f" {TEXT[lang]['verified']}" if user["shop_id"] is not None else ""
    lines = [notice] if notice else []
    lines += [
        f"{person(lang, user['name'])}{badge}",
        f"{label(lang, user['skill'])} | {word(lang, user['availability']).upper()}",
        TEXT[lang]["menu"],
    ]
    return "menu", "\n".join(lines), {}


def find_jobs(conn, user):
    lang = user["language"]
    if user["availability"] == "busy":
        return info(lang, TEXT[lang]["busy"])
    jobs = matching.match_jobs(user["id"], conn=conn)
    if not jobs:
        return info(lang, TEXT[lang]["no_jobs"])
    applied = {
        r["job_id"]
        for r in conn.execute("SELECT job_id FROM applications WHERE worker_id = ?", (user["id"],))
    }
    lines = [TEXT[lang]["apply_prompt"]]
    for i, job in enumerate(jobs, 1):
        mark = TEXT[lang]["applied_mark"] if job["id"] in applied else ""
        lines.append(
            f"{i}. {label(lang, job['category'])} | {word(lang, job['area'])} | "
            f"{money(lang, job['pay'], job['pay_period'])} | {span(lang, job['duration'])}{mark}"
        )
    lines.append(TEXT[lang]["back"])
    return "jobs", "\n".join(lines), {"job_ids": [j["id"] for j in jobs]}


def apply_to_job(conn, user, job_id):
    lang = user["language"]
    # Re-check with the shared matcher: the job may have been filled since it was listed.
    job = next((j for j in matching.match_jobs(user["id"], conn=conn) if j["id"] == job_id), None)
    if job is None:
        return info(lang, TEXT[lang]["gone"])
    try:
        conn.execute(
            "INSERT INTO applications (job_id, worker_id, status) VALUES (?, ?, 'pending')",
            (job_id, user["id"]),
        )
    except sqlite3.IntegrityError:
        return info(lang, TEXT[lang]["duplicate"])
    log_sms(
        conn,
        user["phone"],
        TEXT[lang]["sms_applied"].format(
            job=label(lang, job["category"]),
            place=place(lang, job["area"], job["city"]),
            pay=money(lang, job["pay"], job["pay_period"]),
            duration=span(lang, job["duration"]),
        ),
    )
    return info(lang, TEXT[lang]["sent"])


def my_applications(conn, user):
    lang = user["language"]
    rows = conn.execute(
        """
        SELECT ap.status, j.category, j.pay, j.pay_period, a.area
        FROM applications ap
        JOIN jobs j ON j.id = ap.job_id
        JOIN areas a ON a.id = j.area_id
        WHERE ap.worker_id = ?
        ORDER BY ap.applied_at DESC, ap.id DESC
        LIMIT 5
        """,
        (user["id"],),
    ).fetchall()
    if not rows:
        return info(lang, TEXT[lang]["no_apps"])
    lines = [TEXT[lang]["apps_title"]]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"{i}. {label(lang, r['category'])} | {word(lang, r['area'])} | "
            f"{money(lang, r['pay'], r['pay_period'])} | {word(lang, r['status'])}"
        )
    return info(lang, "\n".join(lines))


def toggle_availability(conn, user):
    lang = user["language"]
    new = "busy" if user["availability"] == "available" else "available"
    conn.execute("UPDATE worker_profiles SET availability = ? WHERE user_id = ?", (new, user["id"]))
    return info(lang, TEXT[lang]["now"].format(value=word(lang, new).upper()))


def my_profile(conn, user):
    lang = user["language"]
    r = conn.execute(
        "SELECT ROUND(AVG(rating), 1) AS avg, COUNT(*) AS total FROM reviews WHERE worker_id = ?",
        (user["id"],),
    ).fetchone()
    t = TEXT[lang]
    return info(lang, t["profile"].format(
        name=person(lang, user["name"]),
        skill=label(lang, user["skill"]),
        place=place(lang, user["area"], user["city"]),
        pay=user["expected_pay"],
        years=user["experience_years"],
        verified=t["yes"] if user["shop_id"] is not None else t["no"],
        rating=t["rating"].format(avg=r["avg"], total=r["total"]) if r["total"] else t["no_rating"],
    ))


def change_language(conn, user):
    return "set_language", CHOOSE_LANGUAGE, {}


# ---------- registration ----------

def ask_area(conn, data):
    lang = data["lang"]
    lines = [TEXT[lang]["ask_area"]]
    lines += [f"{i}. {place(lang, a['area'], a['city'])}" for i, a in enumerate(list_areas(conn), 1)]
    lines.append(TEXT[lang]["cancel"])
    return "reg_area", "\n".join(lines), data


def ask_skill(data):
    lang = data["lang"]
    lines = [TEXT[lang]["ask_skill"]]
    lines += [f"{i}. {label(lang, s)}" for i, s in enumerate(SKILLS, 1)]
    lines.append(TEXT[lang]["cancel"])
    return "reg_skill", "\n".join(lines), data


def save_worker(conn, phone, data, experience):
    lang = data["lang"]
    try:
        cur = conn.execute(
            "INSERT INTO users (name, phone, password_hash, role, area_id) VALUES (?, ?, NULL, 'worker', ?)",
            (data["name"], phone, data["area_id"]),
        )
    except sqlite3.IntegrityError:
        return end(TEXT[lang]["exists"].format(code=code(lang)))
    user_id = cur.lastrowid
    conn.execute(
        """
        INSERT INTO worker_profiles
            (user_id, skill, experience_years, expected_pay, availability, registered_via, shop_id)
        VALUES (?, ?, ?, ?, 'available', 'ussd', NULL)
        """,
        (user_id, data["skill"], experience, data["pay"]),
    )
    set_language(conn, user_id, lang)
    log_sms(
        conn,
        phone,
        TEXT[lang]["sms_welcome"].format(name=data["name"], skill=label(lang, data["skill"]), code=code(lang)),
    )
    return end(TEXT[lang]["registered"].format(code=code(lang)))


def handle_registration(conn, phone, state, data, text):
    """Return the next screen, or None if the input is invalid."""
    if state == "reg_lang":
        if text == "0":
            return end("Goodbye. / خدا حافظ")
        lang = pick(text, LANGUAGES)
        return welcome(lang) if lang else None

    lang = data.get("lang", "en")

    if state == "welcome":
        if text == "1":
            return "reg_name", TEXT[lang]["ask_name"], {"lang": lang}
        return end(TEXT[lang]["goodbye_new"]) if text == "0" else None

    # "0" cancels every step except experience, where 0 years is a real answer.
    if text == "0" and state != "reg_exp":
        return end(TEXT[lang]["cancelled"])

    if state == "reg_name":
        name = " ".join(text.split())
        if not (2 <= len(name) <= 40) or any(c.isdigit() or c in "*#<>|" for c in name):
            return None
        if not any(c.isalpha() for c in name):
            return None
        return ask_area(conn, {**data, "name": name})

    if state == "reg_area":
        area = pick(text, list_areas(conn))
        return ask_skill({**data, "area_id": area["id"]}) if area else None

    if state == "reg_skill":
        skill = pick(text, SKILLS)
        if not skill:
            return None
        return "reg_pay", TEXT[lang]["ask_pay"], {**data, "skill": skill}

    if state == "reg_pay":
        pay = to_number(text)
        if pay is None or not 1 <= pay <= 100000:
            return None
        return "reg_exp", TEXT[lang]["ask_exp"], {**data, "pay": pay}

    if state == "reg_exp":
        years = to_number(text)
        if years is None or years > 60:
            return None
        return save_worker(conn, phone, data, years)

    return None


def handle_worker(conn, user, state, data, text):
    """Return the next screen, or None if the input is invalid."""
    if state == "menu":
        if text == "0":
            return end(TEXT[user["language"]]["bye"])
        actions = {
            "1": find_jobs, "2": my_applications, "3": toggle_availability,
            "4": my_profile, "5": change_language,
        }
        return actions[text](conn, user) if text in actions else None

    if state == "set_language":
        if text == "0":
            return main_menu(user) if user["saved_language"] else end("Goodbye. / خدا حافظ")
        lang = pick(text, LANGUAGES)
        if not lang:
            return None
        set_language(conn, user["id"], lang)
        return main_menu(get_user(conn, user["phone"]), TEXT[lang]["language_set"])

    if state in ("info", "jobs") and text == "0":
        return main_menu(user)

    if state == "jobs":
        job_id = pick(text, data.get("job_ids", []))
        return apply_to_job(conn, user, job_id) if job_id else None

    return None


# ---------- state machine ----------

def dial(conn, phone):
    user = get_user(conn, phone)
    if user is None:
        return choose_first()
    if user["role"] != "worker" or user["skill"] is None:
        return end(TEXT[user["language"]]["not_worker"])
    if user["saved_language"] is None:  # first step: nothing saved yet
        return change_language(conn, user)
    return main_menu(user)


def phone_language(conn, phone, session_id=None):
    """The language this phone chose: saved for workers, else held in its session. None if not chosen."""
    row = conn.execute(
        "SELECT wl.language FROM worker_language wl JOIN users u ON u.id = wl.user_id WHERE u.phone = ?",
        (phone,),
    ).fetchone()
    if row:
        return row["language"]
    row = conn.execute(
        "SELECT data_json FROM ussd_sessions WHERE session_id = ? AND phone = ?",
        (session_id or f"sms-{phone}", phone),
    ).fetchone()
    return json.loads(row["data_json"]).get("data", {}).get("lang") if row else None


def process(conn, session_id, phone, text):
    """Run one USSD step and persist the session. Returns (message, ended)."""
    session = conn.execute(
        "SELECT phone, state, data_json FROM ussd_sessions WHERE session_id = ?", (session_id,)
    ).fetchone()

    if text == END_COMMAND:
        saved = json.loads(session["data_json"]) if session else {}
        lang = saved.get("data", {}).get("lang") or get_language(conn, phone)
        result = end(TEXT[lang]["ended"])
    elif text == DIAL_CODE:
        result = dial(conn, phone)
    elif session is None or session["phone"] != phone:
        return TEXT[get_language(conn, phone)]["no_session"].format(code=code(get_language(conn, phone))), True
    else:
        try:
            saved = json.loads(session["data_json"])
        except ValueError:
            saved = {}
        state, data = session["state"], saved.get("data", {})
        user = get_user(conn, phone)

        if state == "welcome" or state.startswith("reg_"):
            if user is not None:  # registered elsewhere (e.g. by a shop) mid-session
                result = dial(conn, phone)
            else:
                result = handle_registration(conn, phone, state, data, text)
        elif user is None or user["role"] != "worker" or user["skill"] is None:
            result = end(TEXT[get_language(conn, phone)]["no_account"].format(code=code(get_language(conn, phone))))
        else:
            result = handle_worker(conn, user, state, data, text)

        if result is None:  # invalid input: keep state and data, show the screen again
            lang = data.get("lang") or get_language(conn, phone)
            return f"{TEXT[lang]['invalid']}\n\n{saved.get('screen', '')}", False

    state, message, data = result
    if state is None:
        conn.execute("DELETE FROM ussd_sessions WHERE session_id = ?", (session_id,))
        return message, True

    conn.execute(
        """
        INSERT INTO ussd_sessions (session_id, phone, state, data_json, updated_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(session_id) DO UPDATE SET
            phone = excluded.phone, state = excluded.state,
            data_json = excluded.data_json, updated_at = CURRENT_TIMESTAMP
        """,
        (session_id, phone, state, json.dumps({"data": data, "screen": message})),
    )
    return message, False


# ---------- page text ----------

UI = {
    "en": {
        "ussd_title": "USSD Simulator — KaamLink",
        "ussd_banner": "USSD Simulation — Demo Mode (Not a live telecom gateway)",
        "demo": "Demo phones:", "maid_shop": "Topi Maid, Shop Verified", "maid": "Topi Maid, USSD",
        "electrician": "Swabi Electrician, USSD", "new": "New Worker", "unregistered": "Unregistered test phone",
        "n_gulshan": "Gulshan Bibi", "n_shazia": "Shazia Begum", "n_sajid": "Sajid Ali",
        "brand": "KaamLink 786", "sim": "SIM number", "reply": "Type reply or name, then Send",
        "dial": "Dial *786#", "send": "Send", "end": "End Session", "delete": "⌫ Delete",
        "idle": "KaamLink\n\nPress Dial *786#\nto start.", "wait": "Please wait...",
        "ended": "-- session ended --", "network": "Network error.\nWeak signal? Try again.",
        "to_inbox": "Open Simulated SMS Inbox →",
        "sms_title": "Simulated SMS Inbox — KaamLink",
        "sms_banner": "SMS Simulation — Local Demo Inbox (Not connected to a live SMS gateway)",
        "phone": "Phone", "all": "All Messages", "search_label": "Search number", "example": "e.g. 0302-111",
        "search": "Search", "from": "From number", "message": "Message",
        "hint": "MENU, then reply 1, 2, 3...", "send_sms": "Send SMS",
        "how": "All services by message (simulated): send MENU, then reply with the option number.",
        "error": "Message not sent. Check the number (03XX-XXXXXXX) and text.",
        "refresh": "Refresh Inbox", "auto": "Auto-refresh every 5 seconds", "updated": "Updated",
        "failed": "Refresh failed. Check connection.", "count": "message(s), newest first",
        "unknown": "Unknown number", "to": "To phone", "sent_from": "From phone", "simulated": "Simulated",
        "tag": SMS_PREFIX, "empty": "No messages for this selection yet.", "back": "← Back to USSD Simulator",
    },
    "ur": {
        "ussd_title": "یو ایس ایس ڈی نمونہ — کام لنک",
        "ussd_banner": "یو ایس ایس ڈی نمونہ — ڈیمو موڈ (یہ اصل ٹیلی کام سروس نہیں)",
        "demo": "ڈیمو فون:", "maid_shop": "ٹوپی، گھریلو ملازمہ، دکان سے تصدیق شدہ", "maid": "ٹوپی، گھریلو ملازمہ",
        "electrician": "صوابی، الیکٹریشن", "new": "نیا ورکر", "unregistered": "غیر رجسٹرڈ ٹیسٹ فون",
        "n_gulshan": "گلشن بی بی", "n_shazia": "شازیہ بیگم", "n_sajid": "ساجد علی",
        "brand": "کام لنک 786", "sim": "سم نمبر", "reply": "جواب یا نام لکھیں، پھر بھیجیں",
        "dial": "\u2066*786#\u2069 ڈائل کریں", "send": "بھیجیں", "end": "سیشن ختم کریں", "delete": "⌫ مٹائیں",
        "idle": "کام لنک\n\nشروع کرنے کے لیے\n\u2066*786#\u2069 ڈائل کریں", "wait": "انتظار کریں...",
        "ended": "-- سیشن ختم --", "network": "نیٹ ورک کا مسئلہ۔\nدوبارہ کوشش کریں۔",
        "to_inbox": "← پیغامات کا ان باکس کھولیں",
        "sms_title": "پیغامات کا نمونہ ان باکس — کام لنک",
        "sms_banner": "ایس ایم ایس نمونہ — مقامی ڈیمو ان باکس (اصل ایس ایم ایس سروس سے منسلک نہیں)",
        "phone": "فون", "all": "تمام پیغامات", "search_label": "نمبر تلاش کریں", "example": "مثلاً 0302-111",
        "search": "تلاش کریں", "from": "بھیجنے والا نمبر", "message": "پیغام",
        "hint": "MENU لکھیں، پھر 1، 2، 3", "send_sms": "پیغام بھیجیں",
        "how": "تمام خدمات پیغام کے ذریعے (فرضی): MENU بھیجیں، پھر آپشن کا نمبر بھیجیں۔",
        "error": "پیغام نہیں بھیجا گیا۔ نمبر (\u206603XX-XXXXXXX\u2069) اور پیغام دیکھیں۔",
        "refresh": "ان باکس تازہ کریں", "auto": "ہر 5 سیکنڈ بعد خود تازہ کریں", "updated": "تازہ کیا گیا",
        "failed": "تازہ نہیں ہو سکا۔ کنکشن دیکھیں۔", "count": "پیغامات، نئے سب سے اوپر",
        "unknown": "نامعلوم نمبر", "to": "فون پر موصول", "sent_from": "فون سے بھیجا گیا", "simulated": "فرضی",
        "tag": "[کام لنک فرضی نمونہ]", "empty": "ابھی کوئی پیغام نہیں۔", "back": "یو ایس ایس ڈی نمونے پر واپس →",
    },
}


# Urdu text for the shared header and footer, applied on these two pages only.
FRAME_UR = [
    (".sim-banner", "ڈیمو نمونہ: یو ایس ایس ڈی اور ایس ایم ایس فرضی ہیں۔ شناختی کارڈ یا ادائیگی نہیں لی جاتی۔"),
    (".navbar .brand", "کام لنک"),
    (".nav-burger", "مینو"),
    ('.nav-links a[href="/"]', "صفحہ اول"),
    ('.nav-links a[href="/recruiter/dashboard"]', "کام دینے والا"),
    ('.nav-links a[href="/shop/dashboard"]', "دکاندار"),
    ('.nav-links a[href="/ussd"]', "یو ایس ایس ڈی نمونہ"),
    ('.nav-links a[href="/sms"]', "پیغامات کا نمونہ"),
    ('.nav-user a[href="/login"]', "لاگ ان"),
    ('.nav-user a[href="/signup"]', "اکاؤنٹ بنائیں"),
    ('.nav-user a[href="/logout"]', "لاگ آؤٹ"),
    (".footer .container", "کام لنک · سافٹ کام 27 · دکان سے تصدیق کا مطلب صرف پارٹنر دکان پر خود رجسٹریشن ہے۔ شناختی کارڈ نہیں لیا جاتا۔"),
]


def page_language(preferred=None):
    """?lang= wins, then the phone's own choice, then the last choice in this browser."""
    for lang in (request.args.get("lang"), preferred, request.cookies.get("kl_lang")):
        if lang in LANGUAGES:
            return lang
    return "en"


def remember(html, lang):
    response = make_response(html)
    response.set_cookie("kl_lang", lang, max_age=30 * 24 * 3600, samesite="Lax")
    return response


# ---------- inbox language ----------

# Messages written by other modules (recruiter portal, seed data) are translated
# when displayed, so the worker reads them in the chosen language.
ACCEPTED_RE = re.compile(
    r"Good news (?P<worker>.+?)! (?P<boss>.+?) \((?P<boss_phone>[0-9-]+)\) accepted you for an? "
    r"(?P<job>\w+) job in (?P<area>[^,]+), (?P<city>.+?)\. Pay: Rs (?P<pay>[0-9,]+) "
    r"(?P<period>per \w+)\. Please call to confirm\."
)
COMPLETE_RE = re.compile(
    r"Job complete: (?P<job>\w+) for (?P<boss>.+?)\. You were rated (?P<rating>[1-5])/5\. Thank you for your work\."
)
SEED_RE = re.compile(  # the Roman Urdu sample message in seed.py
    r"Mubarak! (?P<boss>.+?) \((?P<boss_phone>[0-9-]+)\) ne aapko (?P<job>\w+) kaam "
    r"\((?P<area>[^,]+), (?P<city>[^,]+), PKR (?P<pay>[0-9,]+)/day\) ke liye select kiya hai\."
)


def localize(body, lang):
    match = ACCEPTED_RE.fullmatch(body) or SEED_RE.fullmatch(body)
    if match:
        m = match.groupdict()
        pay = int(m["pay"].replace(",", ""))
        period = m.get("period") or "per day"
        job = m["job"].lower()
        if lang == "ur":
            return (
                f"خوشخبری! {person(lang, m['boss'])} ({ltr(m['boss_phone'])}) نے آپ کو {word(lang, job)} کے کام کے لیے منتخب کیا ہے، "
                f"{place(lang, m['area'], m['city'])}۔ اجرت: {money(lang, pay, period)}۔ تصدیق کے لیے فون کریں۔"
            )
        return (
            f"Good news! {m['boss']} ({m['boss_phone']}) accepted you for a {job} job in "
            f"{m['area']}, {m['city']}. Pay: {money(lang, pay, period)}. Please call to confirm."
        )
    match = COMPLETE_RE.fullmatch(body)
    if match and lang == "ur":
        return (
            f"کام مکمل: {person(lang, match['boss'])} کے لیے {word(lang, match['job'].lower())} کا کام۔ "
            f"آپ کی ریٹنگ: 5 میں سے {match['rating']}۔ آپ کی محنت کا شکریہ۔"
        )
    return body


def present(row, page_lang):
    lang = row["language"] or page_lang
    body = row["message"]
    if row["direction"] == "outbound":
        body = localize(body.removeprefix(SMS_PREFIX).strip(), lang)
    # Any Urdu on a line makes that line read right to left.
    lines = [(line, any("\u0600" <= c <= "\u06ff" for c in line)) for line in body.split("\n")]
    name = person(lang, row["name"]) if row["name"] else UI[lang]["unknown"]
    return {**dict(row), "name": name, "lang": lang, "t": UI[lang], "lines": lines}


# ---------- routes ----------

@ussd_bp.route("/ussd", methods=["GET"])
def simulator():
    lang = page_language()
    return remember(render_template(
        "ussd.html", dial_code=DIAL_CODE, end_command=END_COMMAND,
        lang=lang, t=UI[lang], frame=FRAME_UR, ui=UI,
        names={code_: person("ur", code_) for code_ in URDU_NAMES},
    ), lang)


@ussd_bp.route("/ussd/api", methods=["POST"])
def api():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        body = {}
    session_id, phone, text = (str(body.get(k) or "").strip() for k in ("session_id", "phone", "input"))

    def reply(message, ended, status=200, lang=None):
        return jsonify({"session_id": session_id, "message": message, "ended": ended, "lang": lang}), status

    if not SESSION_RE.fullmatch(session_id):
        return reply("Invalid session. Please dial again.\nدوبارہ ڈائل کریں۔", True, 400)
    if not PHONE_RE.fullmatch(phone):
        return reply("Invalid phone number.\nUse format 03XX-XXXXXXX.\nفون نمبر درست نہیں۔", True, 400)
    if len(text) > 60:
        return reply("Input too long. Please dial again.\nجواب بہت لمبا ہے۔", True, 400)

    conn = open_db()
    try:
        conn.execute("BEGIN IMMEDIATE")  # one writer at a time: safe against double taps
        before = phone_language(conn, phone, session_id)
        message, ended = process(conn, session_id, phone, text)
        lang = phone_language(conn, phone, session_id) or before
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        return reply("Service busy. Please try again.\nدوبارہ کوشش کریں۔", True, 500)
    finally:
        conn.close()
    return reply(message, ended, lang=lang)


@ussd_bp.route("/sms", methods=["GET"])
def inbox():
    selected = request.args.get("phone", "").strip()[:20]
    query = request.args.get("q", "").strip()[:20]
    term = query or selected  # a typed search wins over the dropdown

    sql = """
        SELECT s.id, s.to_phone, s.message, s.direction,
               datetime(s.created_at, '+5 hours') AS sent_at, u.name, wl.language
        FROM sms_log s
        LEFT JOIN users u ON u.phone = s.to_phone
        LEFT JOIN worker_language wl ON wl.user_id = u.id
    """
    params = []
    if query:
        sql += " WHERE instr(replace(s.to_phone, '-', ''), ?) > 0"
        params.append(query.replace("-", ""))
    elif term:
        sql += " WHERE s.to_phone = ?"
        params.append(term)
    sql += " ORDER BY s.created_at DESC, s.id DESC LIMIT 100"

    conn = open_db()
    try:
        lang = page_language(phone_language(conn, term) if term else None)
        messages = [present(r, lang) for r in conn.execute(sql, params)]
        workers = [
            {"phone": r["phone"], "name": person(lang, r["name"])}
            for r in conn.execute("SELECT name, phone FROM users WHERE role = 'worker' ORDER BY name")
        ]
    finally:
        conn.close()

    return remember(render_template(
        "sms.html", messages=messages, workers=workers, selected=selected, query=query,
        error="error" in request.args, lang=lang, t=UI[lang], frame=FRAME_UR,
    ), lang)


@ussd_bp.route("/sms/send", methods=["POST"])
def send_sms():
    """Simulated incoming SMS: the same services as USSD, answered by message."""
    phone = request.form.get("phone", "").strip()
    text = request.form.get("text", "").strip()
    if not PHONE_RE.fullmatch(phone) or not 1 <= len(text) <= 60 or text == END_COMMAND:
        return redirect(url_for("ussd.inbox", error=1))

    session_id = f"sms-{phone}"  # one running conversation per phone
    conn = open_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO sms_log (to_phone, message, direction) VALUES (?, ?, 'inbound')", (phone, text)
        )
        active = conn.execute("SELECT 1 FROM ussd_sessions WHERE session_id = ?", (session_id,)).fetchone()
        step = DIAL_CODE if not active or text.lower() in MENU_WORDS else text
        before = phone_language(conn, phone, session_id)
        message, ended = process(conn, session_id, phone, step)
        if ended:
            lang = phone_language(conn, phone, session_id) or before or "en"
            message = f"{message}\n{TEXT[lang]['restart']}"
        log_sms(conn, phone, message)
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        return redirect(url_for("ussd.inbox", phone=phone, error=1))
    finally:
        conn.close()
    return redirect(url_for("ussd.inbox", phone=phone))
