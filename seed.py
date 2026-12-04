import os
from werkzeug.security import generate_password_hash
from db import get_connection, get_db_path, init_db


def seed() -> None:
    db_path = get_db_path()
    if os.path.exists(db_path):
        os.remove(db_path)

    init_db()

    with get_connection() as conn:
        cur = conn.cursor()

        # 1. Areas (Topi, Swabi, Islamabad)
        areas_data = [
            ("Topi", "Topi Bazaar"),
            ("Topi", "GIKI Road"),
            ("Swabi", "Swabi City"),
            ("Swabi", "Zaida"),
            ("Islamabad", "G-11"),
            ("Islamabad", "F-10"),
        ]
        area_ids = {}
        for city, area in areas_data:
            cur.execute("INSERT INTO areas (city, area) VALUES (?, ?)", (city, area))
            area_ids[(city, area)] = cur.lastrowid

        # 2. Shopkeepers (2)
        shop_pw = generate_password_hash("shop123")
        shopkeepers = [
            ("Haji Akbar General Store", "0300-5112233", shop_pw, "shopkeeper", area_ids[("Topi", "Topi Bazaar")]),
            ("Bilal Mobile & Easyload", "0312-9004455", shop_pw, "shopkeeper", area_ids[("Islamabad", "G-11")]),
        ]
        shop_ids = {}
        for name, phone, pw, role, area_id in shopkeepers:
            cur.execute(
                "INSERT INTO users (name, phone, password_hash, role, area_id) VALUES (?, ?, ?, ?, ?)",
                (name, phone, pw, role, area_id),
            )
            shop_ids[name] = cur.lastrowid

        # 3. Recruiters (3)
        rec_pw = generate_password_hash("demo123")
        recruiters = [
            ("Ayesha Bibi", "0333-9123456", rec_pw, "recruiter", area_ids[("Topi", "GIKI Road")]),
            ("Tariq Mahmood", "0301-8234567", rec_pw, "recruiter", area_ids[("Swabi", "Swabi City")]),
            ("Sana Farooq", "0345-5345678", rec_pw, "recruiter", area_ids[("Islamabad", "G-11")]),
        ]
        recruiter_ids = {}
        for name, phone, pw, role, area_id in recruiters:
            cur.execute(
                "INSERT INTO users (name, phone, password_hash, role, area_id) VALUES (?, ?, ?, ?, ?)",
                (name, phone, pw, role, area_id),
            )
            recruiter_ids[name] = cur.lastrowid

        # 4. Workers (15)
        # (name, phone, area_key, skill, exp_years, expected_pay, availability, registered_via, shop_name_or_None)
        worker_pw = generate_password_hash("worker123")
        shop_topi = shop_ids["Haji Akbar General Store"]
        shop_isb = shop_ids["Bilal Mobile & Easyload"]

        workers = [
            ("Gulshan Bibi", "0302-1110001", ("Topi", "GIKI Road"), "maid", 5, 1500, "available", "shop", shop_topi),
            ("Shazia Begum", "0302-1110002", ("Topi", "GIKI Road"), "maid", 3, 1200, "available", "ussd", None),
            ("Noreen Bibi", "0302-1110003", ("Topi", "Topi Bazaar"), "maid", 4, 1400, "busy", "ussd", None),
            ("Kamran Khan", "0313-2220001", ("Topi", "GIKI Road"), "electrician", 6, 2500, "available", "shop", shop_topi),
            ("Irfan Ullah", "0313-2220002", ("Topi", "Topi Bazaar"), "electrician", 4, 2000, "available", "ussd", None),
            ("Waseem Ahmad", "0314-3330001", ("Topi", "Topi Bazaar"), "plumber", 7, 2200, "available", "shop", shop_topi),
            ("Zafar Iqbal", "0315-4440001", ("Topi", "GIKI Road"), "driver", 8, 2500, "available", "ussd", None),
            ("Sajid Ali", "0305-5550001", ("Swabi", "Swabi City"), "electrician", 5, 2200, "available", "ussd", None),
            ("Noman Shah", "0306-5550002", ("Swabi", "Swabi City"), "plumber", 4, 1800, "available", "web", None),
            ("Imran Yousaf", "0307-5550003", ("Swabi", "Swabi City"), "painter", 6, 2000, "available", "ussd", None),
            ("Faisal Mehmood", "0308-5550004", ("Swabi", "Zaida"), "gardener", 3, 1500, "busy", "ussd", None),
            ("Rukhsana Bibi", "0321-6660001", ("Islamabad", "G-11"), "maid", 6, 2000, "available", "shop", shop_isb),
            ("Asif Javed", "0322-6660002", ("Islamabad", "G-11"), "driver", 10, 3000, "available", "shop", shop_isb),
            ("Rashid Minhas", "0323-6660003", ("Islamabad", "G-11"), "electrician", 5, 2800, "available", "ussd", None),
            ("Nadia Parveen", "0324-6660004", ("Islamabad", "F-10"), "cook", 4, 2200, "available", "shop", shop_isb),
        ]
        worker_ids = {}
        for name, phone, area_key, skill, exp, pay, avail, via, s_id in workers:
            pw_hash = worker_pw if via == "web" else None
            cur.execute(
                "INSERT INTO users (name, phone, password_hash, role, area_id) VALUES (?, ?, ?, 'worker', ?)",
                (name, phone, pw_hash, area_ids[area_key]),
            )
            uid = cur.lastrowid
            worker_ids[name] = uid
            cur.execute(
                """
                INSERT INTO worker_profiles
                    (user_id, skill, experience_years, expected_pay, availability, registered_via, shop_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, skill, exp, pay, avail, via, s_id),
            )

        # 5. Jobs (8: 7 open, 1 completed)
        jobs_data = [
            (recruiter_ids["Ayesha Bibi"], "maid", area_ids[("Topi", "GIKI Road")], 1500, "per day", "2 days", "open"),
            (recruiter_ids["Ayesha Bibi"], "electrician", area_ids[("Topi", "GIKI Road")], 2500, "per job", "1 day", "open"),
            (recruiter_ids["Ayesha Bibi"], "plumber", area_ids[("Topi", "Topi Bazaar")], 2000, "per job", "1 day", "open"),
            (recruiter_ids["Tariq Mahmood"], "electrician", area_ids[("Swabi", "Swabi City")], 2300, "per day", "1 day", "open"),
            (recruiter_ids["Tariq Mahmood"], "painter", area_ids[("Swabi", "Swabi City")], 2000, "per day", "2 days", "open"),
            (recruiter_ids["Sana Farooq"], "maid", area_ids[("Islamabad", "G-11")], 2000, "per day", "2 days", "open"),
            (recruiter_ids["Sana Farooq"], "driver", area_ids[("Islamabad", "G-11")], 3000, "per day", "1 day", "open"),
            (recruiter_ids["Ayesha Bibi"], "driver", area_ids[("Topi", "GIKI Road")], 2500, "per day", "1 day", "done"),
        ]
        job_ids = []
        for rec_id, cat, a_id, pay, period, dur, status in jobs_data:
            cur.execute(
                """
                INSERT INTO jobs (recruiter_id, category, area_id, pay, pay_period, duration, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (rec_id, cat, a_id, pay, period, dur, status),
            )
            job_ids.append(cur.lastrowid)

        # 6. Sample Applications, Review & Simulated SMS
        # Pending application on Job 1 (Maid in GIKI Road)
        cur.execute(
            "INSERT INTO applications (job_id, worker_id, status) VALUES (?, ?, 'pending')",
            (job_ids[0], worker_ids["Shazia Begum"]),
        )
        # Completed Job 8 (Driver in GIKI Road) -> accepted + reviewed + simulated SMS
        cur.execute(
            "INSERT INTO applications (job_id, worker_id, status) VALUES (?, ?, 'accepted')",
            (job_ids[7], worker_ids["Zafar Iqbal"]),
        )
        cur.execute(
            "INSERT INTO reviews (job_id, reviewer_id, worker_id, rating, comment) VALUES (?, ?, ?, 5, ?)",
            (job_ids[7], recruiter_ids["Ayesha Bibi"], worker_ids["Zafar Iqbal"], "Punctual and polite driver."),
        )
        cur.execute(
            "INSERT INTO sms_log (to_phone, message, direction) VALUES (?, ?, 'outbound')",
            (
                "0315-4440001",
                "[KaamLink Simulation] Mubarak! Ayesha Bibi (0333-9123456) ne aapko Driver kaam (GIKI Road, Topi, PKR 2500/day) ke liye select kiya hai.",
            ),
        )

        conn.commit()
    print(f"Database seeded successfully at {db_path}")


if __name__ == "__main__":
    seed()