from typing import Any, Dict, List, Optional, Union
import sqlite3
from db import get_connection


def is_match(job: Dict[str, Any], worker: Dict[str, Any]) -> bool:
    """
    Single shared matching rule reused by web, USSD, and SMS:
    - job is open
    - worker is available
    - job category matches worker skill (case-insensitive)
    - exact area_id match
    """
    return (
        job["status"] == "open"
        and worker["availability"] == "available"
        and job["category"].strip().lower() == worker["skill"].strip().lower()
        and int(job["area_id"]) == int(worker["area_id"])
    )


def _resolve_worker(worker: Union[int, Dict[str, Any], sqlite3.Row], conn: sqlite3.Connection) -> Optional[Dict[str, Any]]:
    if isinstance(worker, int):
        row = conn.execute(
            """
            SELECT u.id, u.name, u.phone, u.area_id,
                   wp.skill, wp.experience_years, wp.expected_pay,
                   wp.availability, wp.registered_via, wp.shop_id
            FROM users u
            JOIN worker_profiles wp ON wp.user_id = u.id
            WHERE u.id = ? AND u.role = 'worker'
            """,
            (worker,),
        ).fetchone()
        return dict(row) if row else None
    return dict(worker)


def _resolve_job(job: Union[int, Dict[str, Any], sqlite3.Row], conn: sqlite3.Connection) -> Optional[Dict[str, Any]]:
    if isinstance(job, int):
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job,)).fetchone()
        return dict(row) if row else None
    return dict(job)


def match_jobs(
    worker: Union[int, Dict[str, Any], sqlite3.Row],
    conn: Optional[sqlite3.Connection] = None,
) -> List[Dict[str, Any]]:
    """Return open jobs matching a worker (by worker_id or worker dict), highest pay first."""
    owns_conn = conn is None
    conn = conn or get_connection()
    try:
        worker_data = _resolve_worker(worker, conn)
        if not worker_data or worker_data.get("availability") != "available":
            return []

        rows = conn.execute(
            """
            SELECT j.*, a.city, a.area, u.name AS recruiter_name, u.phone AS recruiter_phone
            FROM jobs j
            JOIN areas a ON a.id = j.area_id
            JOIN users u ON u.id = j.recruiter_id
            WHERE j.status = 'open'
            ORDER BY j.pay DESC, j.created_at DESC
            """
        ).fetchall()

        return [dict(r) for r in rows if is_match(dict(r), worker_data)]
    finally:
        if owns_conn:
            conn.close()


def match_workers(
    job: Union[int, Dict[str, Any], sqlite3.Row],
    conn: Optional[sqlite3.Connection] = None,
) -> List[Dict[str, Any]]:
    """
    Return available workers matching an open job (by job_id or job dict).
    Ranked by: shop-registered ("Verified") first, highest avg rating, lowest expected pay.
    """
    owns_conn = conn is None
    conn = conn or get_connection()
    try:
        job_data = _resolve_job(job, conn)
        if not job_data or job_data.get("status") != "open":
            return []

        rows = conn.execute(
            """
            SELECT u.id, u.name, u.phone, u.area_id,
                   a.city, a.area,
                   wp.skill, wp.experience_years, wp.expected_pay,
                   wp.availability, wp.registered_via, wp.shop_id,
                   shop.name AS shop_name,
                   CASE WHEN wp.shop_id IS NOT NULL THEN 1 ELSE 0 END AS is_shop_verified,
                   COALESCE(ROUND(AVG(r.rating), 1), 0) AS avg_rating,
                   COUNT(r.id) AS review_count
            FROM users u
            JOIN worker_profiles wp ON wp.user_id = u.id
            JOIN areas a ON a.id = u.area_id
            LEFT JOIN users shop ON shop.id = wp.shop_id
            LEFT JOIN reviews r ON r.worker_id = u.id
            WHERE u.role = 'worker' AND wp.availability = 'available'
            GROUP BY u.id
            ORDER BY is_shop_verified DESC, avg_rating DESC, wp.expected_pay ASC
            """
        ).fetchall()

        return [dict(r) for r in rows if is_match(job_data, dict(r))]
    finally:
        if owns_conn:
            conn.close()