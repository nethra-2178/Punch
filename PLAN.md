# Punch — Build Plan

Attendance app: Flask + psycopg 3 (no ORM) on Supabase Postgres, plain HTML/CSS/JS frontend, deployed to Vercel.

## Layout

```
Punch/
  .env                 (existing, never touched)   .env.example   .gitignore
  schema.sql  init_db.py  seed.py  app.py (local run)  requirements.txt  vercel.json  README.md
  api/index.py         Vercel entry: imports the Flask app
  punch/               the backend package
    __init__.py        create_app(): config, cookies, blueprints, serves public/ locally
    db.py              connect(): short-lived psycopg conn, prepare_threshold=None
    repo.py            every SQL query (parameterized %s); the only module that touches the DB
    hours.py           PURE hours logic: no DB, no Flask, no clock (now is passed in)
    security.py        login_required, admin_required, CSRF check, login rate limit
    routes_auth.py  routes_employee.py  routes_admin.py
  public/              index.html (login), employee.html, admin.html, admin-employee.html,
                       css/app.css, js/common.js, js/employee.js, js/admin.js, js/admin-employee.js
  tests/               pytest, using an in-memory fake repo. They never connect to a database.
```

## Database (schema.sql, re-runnable)

- `users`, `punches`, `corrections` as specified, plus an index on `punches(user_id, timestamp)`.
- **Append-only punches**: a trigger raises on UPDATE/DELETE of `punches`, so the database enforces it, not just the code.
- **Extra table `login_attempts`** (kind, email, ip, attempted_at): rate limiting can't use memory on serverless, so failures are counted in Postgres. 5 failures per email+IP in 15 minutes gives a 429.
- **Extra columns for corrections** (see decision 1): `corrections.punch_type`, `corrections.punch_time`; `punches.correction_id` (nullable FK), `punches.created_at default now()`.
- RLS enabled on every table, with no policies.

## Hours logic (punch/hours.py)

- `build_sessions(punches, now)`: walks punches in time order. A **session** runs from `in` to `out` and contains break pairs. A session belongs to the IST date of its punch-in, so a 22:00–06:00 shift counts as one session on the start day.
- Worked time = (out − in) − breaks. A break still open at punch-out can't happen (rejected), and in an incomplete session it is capped.
- Session status: `complete`, `in_progress` (open and under 16 h old), or **`incomplete`** (no punch-out after 16 h, or a later punch-in exists). Incomplete sessions count 0 worked hours until an admin corrects them.
- `current_state(punches, now)` → `out | working | on_break`, plus the allowed actions (drives which buttons are enabled).
- `validate_punch(punches, new_type, now)` → `ok | duplicate | error(reason)`. Rejects a double in, out without in, break end without break start, out while on break, and a second break start. The same type within 10 s is a **duplicate**: ignored, returns 200 with the current state.
- `daily_rows(...)`: date, first in, last out, break, total, status. `totals(...)`: ISO week (Mon–Sun) and calendar month, both in IST.
- All timestamps are UTC `datetime`s. Conversion to Asia/Kolkata happens only for day grouping and display (`zoneinfo` + `tzdata`, which Windows needs).

## API (JSON; the browser talks only to Flask)

- Auth: `POST /api/login`, `POST /api/logout`, `GET /api/me` (returns role + CSRF token), `POST /api/me/password`
- Employee: `GET /api/me/status`, `POST /api/punch {type}` (no time field accepted), `GET /api/me/today`, `GET /api/me/history?from&to`, `GET /api/me/totals`. **No employee route takes a user id.** All of them use `session["user_id"]`.
- Admin (`@admin_required`): `overview?date`, `attendance?from&to&user_id&department`, `employees` (list/create), `employees/<id>` (edit), `.../deactivate`, `.../activate`, `.../reset-password` (generates a temporary password, shown once), `employees/<id>/history`, `summary?month`, `summary.csv?month`, `corrections` (list/create, reason required).
- Punch writes take `pg_advisory_xact_lock(user_id)` inside the transaction, so two simultaneous taps can't both pass validation. This works with the transaction pooler.
- Each request re-checks that the user is still active, so deactivation takes effect immediately.

## Security

Werkzeug hashes. Signed-cookie session with HttpOnly, SameSite=Lax, and Secure when running on Vercel. CSRF: a per-session token is required in the `X-CSRF-Token` header on every POST/PATCH/DELETE (constant-time compare). Origin is checked too. Parameterized SQL only. Generic "invalid email or password" message. CSV cells starting with `= + - @` are escaped. Security headers (CSP, nosniff, frame-deny).
Tests prove that an employee gets 403 on every admin route, can't reach another user's data, and that POSTs without a CSRF token fail.

## Frontend

Mobile-first single CSS file. The employee page has large punch buttons (enabled by state), a status badge, a live timer (computed client-side from server-sent seconds plus elapsed time, display only), today's timeline, history, and week/month totals. Admin has overview cards, a filterable table, an employee detail page, a monthly summary with CSV export, employee management, and a corrections form. The login page redirects by role, and each page calls `/api/me` and bounces to login if the role is wrong. The data itself is always protected server-side.

## Vercel

`api/index.py` exposes `app`. `vercel.json` rewrites `/(.*)` → `/api/index`. Static files in `public/` are served by Vercel's filesystem layer first; Flask also serves them locally. No disk writes, no in-memory state.

## Build order (I'll run each step and report before moving on)

1. schema.sql + init_db.py → run against Supabase, verify the tables exist
2. hours.py + pytest
3. API routes + security tests (fake repo)
4. Employee page → run locally
5. Admin page → run locally
6. Vercel config
7. README, requirements, .env.example, .gitignore

## Decisions for your approval

1. **Missed-punch corrections vs. "client never sends the time".** Employee punches never carry a time. Corrections are the one exception: an admin enters the missed punch's time. That inserts a punch row linked to a `corrections` row (mandatory reason, created_by, server `created_at`). The punch is validated so the session stays consistent and shows as "corrected" in the UI. Nothing is ever edited or deleted.
2. **Stuck sessions**: if an employee forgot to punch out, a new punch-in is allowed once the open session is over 16 h old. The old session stays flagged `incomplete` for the admin.
3. **Admins don't punch** and don't appear in attendance lists.
4. **"Incomplete" overview card** = employees with an uncorrected incomplete session in the last 30 days.
5. **Running against your Supabase DB**: I'll run `init_db.py` and `seed.py` there (that's their purpose). Tests never touch it. seed.py skips users and punches that already exist, so it's safe to re-run.
6. Small addition: a "change my password" form for every user, so the admin can replace `change-me`.

## Approved changes (added after review)

- **Change my password** on both the employee page and the admin page (`POST /api/me/password`, requires the current password).
- **Admin account creation**: the admin page can create accounts with role `employee` or `admin`.
- **Optional public sign-up** (`public/signup.html`, `POST /api/signup`, `GET /api/signup/enabled`):
  - Off by default. On only when env `ALLOW_SIGNUP=true`. Otherwise the API returns 404 and the login page hides the link.
  - Always creates `role='employee'`. Any role field in the request is ignored.
  - Rate-limited through `login_attempts` (5 attempts per IP per hour, tagged by kind).
  - Validates the email format, normalizes it to lowercase, and gives a generic message if the email is already taken.
- **Password strength** (sign-up, admin create, change password): at least 10 characters, at least one letter and one digit, not the email itself, and not on a short list of common passwords.
