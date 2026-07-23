import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "members.db")


def get_connection() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS members (
            membership_id TEXT PRIMARY KEY,
            full_name     TEXT NOT NULL,
            dob           TEXT NOT NULL,
            phone         TEXT NOT NULL,
            plan          TEXT NOT NULL,
            guest_passes_remaining INTEGER NOT NULL,
            renewal_date  TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS booked_classes (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            membership_id TEXT NOT NULL,
            class_name    TEXT NOT NULL,
            class_date    TEXT NOT NULL,
            FOREIGN KEY (membership_id) REFERENCES members(membership_id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS callback_requests (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            caller_name    TEXT NOT NULL,
            phone_number   TEXT NOT NULL,
            preferred_time TEXT NOT NULL,
            reason         TEXT,
            status         TEXT NOT NULL DEFAULT 'Pending',
            created_at     TEXT NOT NULL
        )
    """)

    # Seed only if the table is empty
    cur.execute("SELECT COUNT(*) FROM members")
    if cur.fetchone()[0] == 0:
        members = [
            ("1001", "Raj Patel",       "1995-03-15", "+91-98765-43210", "Premium",  3, "2027-01-15"),
            ("1002", "Dhruv Shah",      "1992-07-22", "+91-98765-43211", "Basic",    1, "2026-09-30"),
            ("1003", "Meet Patel",      "1998-11-03", "+91-98765-43212", "Premium",  5, "2027-03-20"),
            ("1004", "Tirth Patel",     "1990-06-30", "+91-98765-43213", "Student",  2, "2026-08-15"),
            ("1005", "Harsh Mehta",     "2000-01-12", "+91-98765-43214", "Basic",    0, "2026-10-10"),
            ("1006", "Aarav Joshi",     "1997-04-18", "+91-98765-43215", "Premium",  4, "2027-02-28"),
            ("1007", "Krish Patel",     "1993-09-25", "+91-98765-43216", "Basic",    2, "2026-11-15"),
            ("1008", "Parth Modi",      "1996-12-08", "+91-98765-43217", "Premium",  3, "2027-04-01"),
            ("1009", "Nisarg Desai",    "1999-02-14", "+91-98765-43218", "Student",  1, "2026-12-20"),
            ("1010", "Yash Shah",       "1994-08-07", "+91-98765-43219", "Premium",  5, "2027-01-31"),
            ("1034", "Priyansh Patel",  "2001-05-20", "+91-98765-43220", "Basic",    2, "2026-09-15"),
            ("1048", "Jay Shah",        "1991-10-11", "+91-98765-43221", "Premium",  3, "2027-05-10"),
            ("1089", "Dev Patel",       "1988-03-27", "+91-98765-43222", "Basic",    1, "2026-08-30"),
            ("1125", "Manan Mehta",     "1997-07-03", "+91-98765-43223", "Student",  2, "2026-11-01"),
            ("2010", "Rohan Desai",     "1995-11-16", "+91-98765-43224", "Premium",  4, "2027-02-15"),
            ("2015", "Vivaan Sharma",   "1993-01-29", "+91-98765-43225", "Basic",    0, "2026-10-25"),
            ("2023", "Arjun Nair",      "1998-06-05", "+91-98765-43226", "Premium",  3, "2027-03-10"),
            ("2031", "Kavya Iyer",      "1996-09-12", "+91-98765-43227", "Student",  2, "2026-12-05"),
            ("2045", "Ananya Reddy",    "2000-04-22", "+91-98765-43228", "Premium",  5, "2027-04-20"),
            ("2050", "Ishaan Gupta",    "1994-12-30", "+91-98765-43229", "Basic",    1, "2026-09-01"),
        ]
        cur.executemany(
            "INSERT INTO members VALUES (?, ?, ?, ?, ?, ?, ?)", members
        )

        classes = [
            ("1001", "Yoga Flow",     "2026-07-21"),
            ("1001", "HIIT Blast",    "2026-07-23"),
            ("1003", "Spin Class",    "2026-07-22"),
            ("1004", "Yoga Flow",     "2026-07-21"),
            ("1006", "Zumba",         "2026-07-22"),
            ("1008", "CrossFit",      "2026-07-24"),
            ("1010", "Boxing Basics", "2026-07-25"),
            ("2010", "HIIT Blast",    "2026-07-23"),
            ("2023", "Yoga Flow",     "2026-07-21"),
            ("2045", "Strength Training", "2026-07-24"),
        ]
        cur.executemany(
            "INSERT INTO booked_classes (membership_id, class_name, class_date) VALUES (?, ?, ?)",
            classes,
        )

    conn.commit()
    conn.close()


def get_member(membership_id: str) -> dict | None:
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM members WHERE membership_id = ?", (membership_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_booked_classes(membership_id: str) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT class_name, class_date FROM booked_classes WHERE membership_id = ?",
        (membership_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_callback_request(
    caller_name: str,
    phone_number: str,
    preferred_time: str,
    reason: str = "",
) -> dict:
    """Insert a callback request. Returns success/failure dict for the LLM."""
    try:
        conn = get_connection()
        conn.execute(
            """INSERT INTO callback_requests
               (caller_name, phone_number, preferred_time, reason, status, created_at)
               VALUES (?, ?, ?, ?, 'Pending', ?)""",
            (caller_name, phone_number, preferred_time, reason, datetime.now().isoformat()),
        )
        conn.commit()
        conn.close()
        return {"success": True, "message": "Callback request has been saved successfully."}
    except Exception as e:
        return {"success": False, "message": f"Failed to save callback request: {e}"}


# Standalone test: python -m app.db
if __name__ == "__main__":
    init_db()
    print("=== All members ===")
    conn = get_connection()
    for row in conn.execute("SELECT * FROM members"):
        print(dict(row))
    conn.close()

    print("\n=== Booked classes for 1001 ===")
    print(get_booked_classes("1001"))

    print("\n=== Lookup 1004 ===")
    print(get_member("1004"))

    print("\n=== Callback test ===")
    result = create_callback_request("Test User", "+91-99999-00000", "Tomorrow morning", "Testing")
    print(result)

    print("\n=== All callback requests ===")
    conn = get_connection()
    for row in conn.execute("SELECT * FROM callback_requests"):
        print(dict(row))
    conn.close()
