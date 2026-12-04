from db import get_connection
from matching import match_jobs, match_workers


def main() -> None:
    with get_connection() as conn:
        print("=== DATABASE COUNTS ===")
        for table in ["areas", "users", "worker_profiles", "jobs", "applications", "reviews", "sms_log"]:
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"  {table:16s}: {count}")

        role_counts = conn.execute("SELECT role, COUNT(*) AS c FROM users GROUP BY role ORDER BY role").fetchall()
        print("\n=== USERS BY ROLE ===")
        for row in role_counts:
            print(f"  {row['role']:12s}: {row['c']}")

        print("\n=== MATCHING: match_workers(job) FOR ALL OPEN JOBS ===")
        jobs = conn.execute(
            """
            SELECT j.*, a.city, a.area
            FROM jobs j
            JOIN areas a ON a.id = j.area_id
            WHERE j.status = 'open'
            ORDER BY j.id
            """
        ).fetchall()

        for job in jobs:
            matched = match_workers(job["id"], conn=conn)
            print(f"\nJob #{job['id']}: {job['category'].title()} in {job['area']}, {job['city']} (PKR {job['pay']} {job['pay_period']}, {job['duration']})")
            if not matched:
                print("  -> No matching workers")
            for w in matched:
                badge = f"[Shop Verified: {w['shop_name']}]" if w["is_shop_verified"] else "[USSD/Web]"
                print(f"  -> {w['name']} ({w['phone']}) | exp: {w['experience_years']}y | expected: PKR {w['expected_pay']} | {badge}")

        print("\n=== MATCHING: match_jobs(worker) SAMPLES ===")
        sample_workers = conn.execute(
            """
            SELECT u.id, u.name, wp.skill, wp.availability, a.area, a.city
            FROM users u
            JOIN worker_profiles wp ON wp.user_id = u.id
            JOIN areas a ON a.id = u.area_id
            WHERE u.name IN ('Gulshan Bibi', 'Noreen Bibi', 'Sajid Ali', 'Asif Javed')
            ORDER BY u.id
            """
        ).fetchall()

        for w in sample_workers:
            matched = match_jobs(w["id"], conn=conn)
            print(f"\nWorker: {w['name']} ({w['skill']}, {w['area']}, {w['city']}, {w['availability']})")
            if not matched:
                print("  -> No open matching jobs (expected for busy/unmatched workers)")
            for j in matched:
                print(f"  -> Job #{j['id']}: {j['category'].title()} by {j['recruiter_name']} | PKR {j['pay']} {j['pay_period']} ({j['duration']})")


if __name__ == "__main__":
    main()