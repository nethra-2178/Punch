"""Seed sample data: 1 admin, 8 employees, ~2 weeks of realistic punches.

Usage:  python seed.py
Safe to re-run: existing users (by email) are left untouched, and punches are only
generated for seeded employees who have no punches yet.
"""
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

from werkzeug.security import generate_password_hash  # noqa: E402

from punch.db import connect, safe_error  # noqa: E402
from punch.hours import IST  # noqa: E402

ADMIN = ("Admin", "admin@example.com", "change-me", "admin", "Management")
EMPLOYEE_PASSWORD = "Welcome-2026"
EMPLOYEES = [
    # name, email, department, profile
    ("Priya Sharma", "priya@example.com", "Engineering", "day"),
    ("Rahul Verma", "rahul@example.com", "Engineering", "day"),
    ("Ananya Iyer", "ananya@example.com", "Sales", "day"),
    ("Karthik Nair", "karthik@example.com", "Sales", "late"),
    ("Sneha Patel", "sneha@example.com", "Operations", "day"),
    ("Arjun Reddy", "arjun@example.com", "Operations", "forgetful"),
    ("Meera Joshi", "meera@example.com", "HR", "day"),
    ("Vikram Singh", "vikram@example.com", "Support", "night"),
]
DAYS = 14


def at(d: date, hh: int, mm: int, jitter: int, rnd: random.Random) -> datetime:
    t = datetime.combine(d, time(hh, mm), IST) + timedelta(minutes=rnd.randint(-jitter, jitter),
                                                           seconds=rnd.randint(0, 59))
    return t.astimezone(timezone.utc)


def day_punches(profile: str, d: date, rnd: random.Random) -> list[tuple[str, datetime]]:
    if profile == "night":
        start = at(d, 22, 0, 10, rnd)
        brk = start + timedelta(hours=3, minutes=rnd.randint(0, 40))
        return [("in", start), ("break_start", brk),
                ("break_end", brk + timedelta(minutes=rnd.randint(25, 45))),
                ("out", at(d + timedelta(days=1), 6, 0, 15, rnd))]
    start = at(d, 10 if profile == "late" else 9, 15 if profile == "late" else 0, 25, rnd)
    lunch = at(d, 13, 10, 20, rnd)
    p = [("in", start), ("break_start", lunch),
         ("break_end", lunch + timedelta(minutes=rnd.randint(30, 55)))]
    if rnd.random() < 0.4:                                   # afternoon tea break
        tea = at(d, 16, 15, 15, rnd)
        p += [("break_start", tea), ("break_end", tea + timedelta(minutes=rnd.randint(10, 20)))]
    end = at(d, 19 if profile == "late" else 18, 0, 40, rnd)
    p.append(("out", end))
    return p


def main() -> int:
    rnd = random.Random(2026)
    now = datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    created, punch_count = [], 0
    try:
        with connect() as conn:
            def ensure_user(name, email, password, role, dept):
                row = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()
                if row:
                    return row["id"], False
                row = conn.execute(
                    """INSERT INTO users (name, email, password_hash, role, department)
                       VALUES (%s, %s, %s, %s, %s) RETURNING id""",
                    (name, email, generate_password_hash(password), role, dept)).fetchone()
                created.append(email)
                return row["id"], True

            ensure_user(*ADMIN)
            for name, email, dept, profile in EMPLOYEES:
                uid, _ = ensure_user(name, email, EMPLOYEE_PASSWORD, "employee", dept)
                has = conn.execute("SELECT 1 FROM punches WHERE user_id = %s LIMIT 1", (uid,)).fetchone()
                if has:
                    continue
                rows = []
                for back in range(DAYS, -1, -1):
                    d = today - timedelta(days=back)
                    if d.weekday() >= 5 or rnd.random() < 0.06:          # weekends / leave
                        continue
                    punches = day_punches(profile, d, rnd)
                    if profile == "forgetful" and back in (3, 9):        # forgot to punch out
                        punches = [p for p in punches if p[0] != "out"]
                    rows += [(uid, t, ts) for t, ts in punches if ts <= now]  # nothing in the future
                conn.cursor().executemany(
                    'INSERT INTO punches (user_id, punch_type, "timestamp") VALUES (%s, %s, %s)', rows)
                punch_count += len(rows)
            conn.commit()
    except Exception as exc:  # noqa: BLE001
        print("Seeding failed:", safe_error(exc), file=sys.stderr)
        return 1

    print(f"Created {len(created)} user(s): {', '.join(created) or 'none (already seeded)'}")
    print(f"Inserted {punch_count} sample punches.")
    print(f"Employee logins: <name>@example.com / {EMPLOYEE_PASSWORD}")
    print()
    print("!" * 70)
    print("  REMINDER: the admin account is admin@example.com / change-me")
    print("  Log in and change that password immediately (top bar -> Change password).")
    print("!" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
