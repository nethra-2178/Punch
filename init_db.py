"""Create or update the database schema. Safe to re-run.

Usage:  python init_db.py
Reads DATABASE_URL from the environment / .env. Never prints the connection string.
"""
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

from punch.db import connect, safe_error  # noqa: E402

TABLES = ("users", "corrections", "punches", "login_attempts")
REQUIRED_COLUMNS = {
    "users": {"id", "name", "email", "password_hash", "role", "department", "active", "created_at"},
    "corrections": {"id", "user_id", "date", "punch_type", "punch_time", "note", "created_by",
                    "created_at"},
    "punches": {"id", "user_id", "punch_type", "timestamp", "correction_id", "created_at"},
    "login_attempts": {"id", "kind", "email", "ip", "attempted_at"},
}


def main() -> int:
    sql = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    try:
        with connect() as conn:
            conn.execute(sql)  # no parameters -> runs as one multi-statement script
            conn.commit()
            rows = conn.execute(
                """SELECT c.relname AS name, c.relrowsecurity AS rls
                     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = current_schema() AND c.relkind = 'r'
                      AND c.relname = ANY(%s)
                    ORDER BY c.relname""",
                (list(TABLES),),
            ).fetchall()
            cols = conn.execute(
                """SELECT table_name, column_name FROM information_schema.columns
                    WHERE table_schema = current_schema() AND table_name = ANY(%s)""",
                (list(TABLES),),
            ).fetchall()
            trig = conn.execute(
                "SELECT 1 FROM pg_trigger WHERE tgname = 'punches_append_only_trg'"
            ).fetchone()
    except Exception as exc:  # noqa: BLE001
        print("Schema setup failed:", safe_error(exc), file=sys.stderr)
        return 1

    found = {r["name"]: r["rls"] for r in rows}
    have: dict[str, set] = {}
    for c in cols:
        have.setdefault(c["table_name"], set()).add(c["column_name"])
    ok = bool(trig)
    for t in TABLES:
        missing = REQUIRED_COLUMNS[t] - have.get(t, set())
        state = "missing" if t not in found else ("RLS on" if found[t] else "RLS OFF")
        cols_state = f"columns MISSING: {', '.join(sorted(missing))}" if missing else "all columns present"
        print(f"  {t:<15} {state:<8} {cols_state}")
        ok = ok and bool(found.get(t)) and not missing
    print(f"  append-only trigger on punches: {'present' if trig else 'MISSING'}")
    print("Schema OK." if ok else "Schema incomplete!")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
