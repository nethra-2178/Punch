# Punch: attendance app

Employees punch in and out (and take breaks) from their phones. Admins see who is present, fix missed punches and export monthly reports.

- **Backend:** Python 3.11+, Flask, psycopg 3 (plain parameterized SQL, no ORM)
- **Frontend:** plain HTML, CSS and JavaScript in `public/`, with no build step
- **Database:** PostgreSQL on Supabase (transaction pooler, port 6543)
- **Hosting:** Vercel serverless (`api/index.py`)

All times are stored as `TIMESTAMPTZ` (UTC) and shown in **Asia/Kolkata**. Every punch is timestamped by the server; the browser never sends a time.

---

## Project layout

```
api/index.py        Vercel entry point (exposes the Flask app)
app.py              local development server
punch/              backend package
  hours.py          all hours logic: pure, no DB, fully unit-tested
  repo.py           all SQL (parameterized)
  security.py       login/admin decorators, CSRF, rate limiting
  routes_*.py       JSON API
public/             static pages, CSS and JS
schema.sql          database schema (safe to re-run)
init_db.py          applies schema.sql and verifies it
seed.py             sample data (1 admin, 8 employees, 2 weeks of punches)
tests/              pytest suite (in-memory fake DB; never touches your data)
```

---

## Local setup (VS Code, Windows)

1. **Open the folder** in VS Code: *File → Open Folder → `Punch`*. Open a terminal (*Terminal → New Terminal*).

2. **Create and activate a virtual environment**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
   If PowerShell blocks the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
   In VS Code, *Ctrl+Shift+P → Python: Select Interpreter* and pick `.\venv\Scripts\python.exe`.

3. **Install dependencies**
   ```powershell
   pip install -r requirements.txt
   pip install -r requirements-dev.txt   # optional: pytest
   ```

4. **Configure `.env`.** Copy `.env.example` to `.env` and fill in:
   - `DATABASE_URL`: from Supabase, *Connect → Transaction pooler* (port **6543**). Replace `[YOUR-PASSWORD]` with your password, **without the square brackets**. If the password contains special characters, URL-encode them (`@`→`%40`, `%`→`%25`, `#`→`%23`, `/`→`%2F`, `:`→`%3A`), or use a letters-and-digits password.
   - `SECRET_KEY`: generate one with
     ```powershell
     python -c "import secrets; print(secrets.token_hex(32))"
     ```
     The app refuses to start with a key shorter than 32 characters.
   - `ALLOW_SIGNUP` (optional): `true` enables the public employee sign-up page. The default is off.

5. **Create the tables**
   ```powershell
   python init_db.py
   ```
   It prints each table with its RLS state and checks that every column exists. It is safe to run again at any time, and it also upgrades tables created by older versions of the schema.

6. **Load sample data** (optional)
   ```powershell
   python seed.py
   ```
   This creates `admin@example.com` / `change-me` and 8 employees (`priya@example.com`, `rahul@example.com`, … / `Welcome-2026`). **Log in as admin and change that password right away** (top bar → *Change password*).

7. **Run the app**
   ```powershell
   python app.py
   ```
   Open <http://127.0.0.1:5000>. To try it from your phone on the same Wi-Fi, change `host="127.0.0.1"` to `"0.0.0.0"` in `app.py` and open `http://<your-PC-IP>:5000`.

### Windows note: "DLL load failed … Application Control policy has blocked this file"

Windows **Smart App Control** blocks the database driver bundled with `psycopg[binary]`. Install the PostgreSQL client, which ships a Microsoft-signed `libpq.dll`:

```powershell
winget install --id PostgreSQL.PostgreSQL.17 -e
```

The app detects `C:\Program Files\PostgreSQL\*\bin\libpq.dll` automatically on Windows. Linux and Vercel are unaffected.

### Running the tests

```powershell
python -m pytest            # unit + API + security tests, no database needed
```

The tests use an in-memory fake database and refuse to open a real connection.
One optional test checks the real SQL against Supabase inside a temporary schema that is **always rolled back**, so nothing is written to your data:

```powershell
$env:RUN_DB_TESTS = "1"; python -m pytest tests/test_repo_integration.py; Remove-Item Env:RUN_DB_TESTS
```

---

## Deploying to Vercel from a private GitHub repo

### 1. Put the code on GitHub (private)

1. On GitHub: **New repository** → name it (e.g. `punch`) → choose **Private** → *Create* (don't add a README).
2. In the VS Code terminal, inside `Punch`:
   ```powershell
   git init
   git add .
   git status
   ```
   **Check that `.env` is NOT in the list.** It is excluded by `.gitignore`; `git check-ignore .env` should print `.env`. If it shows up, stop and fix `.gitignore` before committing.
   ```powershell
   git commit -m "Punch attendance app"
   git branch -M main
   git remote add origin https://github.com/<you>/punch.git
   git push -u origin main
   ```

### 2. Create the Vercel project

1. Sign in at <https://vercel.com> with GitHub.
2. **Add New… → Project → Import Git Repository**. If the private repo isn't listed, click *Adjust GitHub App Permissions* and grant Vercel access to it.
3. On the configure screen:
   - **Framework Preset:** *Other*
   - **Root Directory:** the folder that contains `vercel.json` (leave as `./` if the repo root is `Punch`)
   - Leave the Build and Output settings at their defaults.
4. Open **Environment Variables** and add these (Production, and Preview if you use preview deployments):

   | Name | Value |
   |---|---|
   | `DATABASE_URL` | the same transaction-pooler URL as in `.env` (port 6543, no brackets, special characters encoded) |
   | `SECRET_KEY` | a **new** value from `python -c "import secrets; print(secrets.token_hex(32))"`. Don't reuse your local one. |
   | `ALLOW_SIGNUP` | `false` (or `true` to allow employee self sign-up) |

   Paste values without quotes or spaces around them.
5. Click **Deploy**. When it finishes, open the URL.

### 3. After the first deploy

- The database is shared, so if you already ran `python init_db.py` locally there is nothing more to do. Otherwise run it once from your PC.
- Log in as the admin and **change the password**. Create real accounts under *Employees* and deactivate the sample ones.
- **Performance tip:** set the function region close to your Supabase region (*Project → Settings → Functions → Function Region*, e.g. `bom1` Mumbai for Supabase `ap-south-1`). Each request opens a fresh database connection, so distance matters.
- Changing an environment variable requires a redeploy (*Deployments → … → Redeploy*).
- Every `git push` to `main` deploys automatically.

---

## How it works

### Hours rules (`punch/hours.py`)
- Punches are grouped into **sessions** (punch-in → punch-out), not calendar days. A night shift from 22:00 to 06:00 is one session, counted on the date it started.
- Worked time = (out − in) − breaks.
- Sequence rules (checked on the server): no double punch-in, no punch-out without punch-in, no break end without a break start, no punch-out while on break.
- The same button pressed again within **10 seconds** is ignored as a duplicate.
- A session with no punch-out after **16 hours** becomes **incomplete**: it counts 0 hours and is flagged for the admin. The employee can punch in again.

### Corrections
Punches are **append-only**: a database trigger blocks UPDATE and DELETE. To fix a missed punch, an admin adds it in *Corrections* with the date and time (IST) and a **mandatory reason**. That stores a correction record (who, when, why) and a linked punch, which shows as "Corrected" everywhere. A correction is rejected if it would make the history inconsistent.

### Security
- Passwords are hashed with Werkzeug (scrypt). Sessions are signed cookies (`HttpOnly`, `SameSite=Lax`, `Secure` on Vercel) and expire after 12 hours.
- Every route identifies the user from the session, never from an id sent by the browser. Employee routes take no user ids at all. Admin routes use `@admin_required`.
- CSRF: every state-changing request needs the per-session `X-CSRF-Token` header, must be JSON, and must come from the same origin.
- Login lockout: after 5 failed attempts for an email, login is blocked for 15 minutes; a single IP is limited too. Sign-up is limited to 5 attempts per IP per hour. Counters live in Postgres because serverless functions keep no memory.
- Changing or resetting a password, or deactivating an account, logs out that user's other sessions immediately.
- Row Level Security is enabled on every table with no policies, and the Supabase `anon` and `authenticated` roles have no table grants, so the public Supabase API can't read anything. Only the Flask backend talks to the database; the browser never sees credentials.
- A strict Content-Security-Policy is in place (no inline scripts or styles), and all page content is inserted with `textContent`. The CSV export neutralizes spreadsheet formulas.

### Password policy
At least 10 characters, with at least one letter and one digit; not the email address and not a common password. This applies to sign-up, admin-created accounts and password changes. The seeded `change-me` admin password is exempt only because the seed script writes it directly, which is why you must change it.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `SECRET_KEY is missing or too short` | Set a 64-character hex key (see step 4). |
| `ProgrammingError: details hidden; check that DATABASE_URL …` | The URL is malformed: remove `[ ]` around the password and URL-encode special characters. |
| `Schema incomplete!` from `init_db.py` | Read the "columns MISSING" lines. Re-running usually fixes it, because `schema.sql` adds missing columns. |
| Vercel 500 on every API call | Check *Deployments → Functions → Logs*. Usually a missing `DATABASE_URL` or `SECRET_KEY` in the Vercel environment variables. |
| Logged out unexpectedly | Sessions last 12 hours; a password reset or deactivation also logs the user out. |
