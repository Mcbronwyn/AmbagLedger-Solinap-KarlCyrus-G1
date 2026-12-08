# AmbagLedger: Transparent Class Fund and Micro-Contribution Tracker

- **Developer:** Karl Cyrus P. Solinap
- **Course & Section:** CSIT327 – Information Management 2 (Section G1)
- **Institution:** Cebu Institute of Technology – University
- **Live Deployment URL:** [https://ambagledger-solinap-karlcyrus-g1.onrender.com](https://ambagledger-solinap-karlcyrus-g1.onrender.com)
- **GitHub Repository:** [https://github.com/Mcbronwyn/AmbagLedger-Solinap-KarlCyrus-G1](https://github.com/Mcbronwyn/AmbagLedger-Solinap-KarlCyrus-G1)
- **Final SDD / SRS Document:** [docs/AmbagLedger-Solinap-KarlCyrus-G1-SDD.pdf](docs/AmbagLedger-Solinap-KarlCyrus-G1-SDD.pdf)

---

## 1. Project Overview

**AmbagLedger** is a centralized, database-driven financial tracking web application built for university class sections and student organizations to manage collective micro-contributions (*"ambagan"*). Backed by a normalized **Supabase PostgreSQL** database and deployed over HTTPS on **Render**, the system replaces manual single-entry paper notebooks with role-segregated administrative controls for **Class Treasurers** and real-time, read-only transparency dashboards for **Class Members**.

---

## 2. Technology Stack

| Layer | Technology |
| --- | --- |
| **Backend Framework** | Python 3 / Django `5.2.19` |
| **Database** | Hosted **Supabase PostgreSQL** (`PostgreSQL 17.11`, `psycopg 3.3.9`, `psycopg-pool 3.3.3`, SSL `require`, 6 composite performance indexes) |
| **Frontend** | Server-rendered Django Templates, Responsive HTML5, CSS3 (`static/css/app.css` minimal frosted design system), Vanilla JavaScript (`static/js/app.js` collapsible sidebar, instant table search, invite copy, live receipt preview & modal viewer) |
| **Production WSGI Server** | Gunicorn (`27.0.1`, `gthread` workers via `Procfile`) |
| **Static Files** | WhiteNoise (`6.12.0`) with `CompressedManifestStaticFilesStorage` |
| **Cloud Hosting** | Render Web Service (Free Tier, Public HTTPS, deployed from `main`) |
| **Configuration** | Environment variables via `python-dotenv` (`.env` locally, Render Environment tab in production) |

---

## 3. Implemented Features

### Standard & Account Features (`F-01`)
- **Institutional Email Authentication:** Custom `CustomUser` model (`users` table) using email login, PBKDF2-SHA256 password hashing, and case-insensitive unique email enforcement (`BR-01`).
- **Role-Based Access Control (RBAC):** Database-level `CheckConstraint` (`TREASURER` vs. `MEMBER`, `BR-02`), dedicated role dashboards, and `@treasurer_required` / `@member_required` decorators returning HTTP `403` on unauthorized access.
- **Session & Profile Security:** CSRF-protected `POST`-only logout (`405` on `GET`), safe `next` redirect validation, and self-service profile viewing and editing (`/accounts/profile/`).

### Core Class Workspace & Roster Features (`F-02`, `F-03`)
- **Class Section Workspaces (`F-02`):** Full Treasurer CRUD (`Create`, `Read`, `Update`, `Delete` with confirmation) for `sections` with auto-generated 8-character uppercase alphanumeric `invite_code` (`BR-03`) and strict ownership isolation (IDOR `403` blocking).
- **Member Onboarding & Roster Moderation (`F-03`):** Student self-enrollment via invite code and university student ID (`section_members`), single enrollment per section (`BR-04`), per-section unique Student ID validation, 50-student active capacity cap enforced atomically with `select_for_update()` (`BR-05`), `POST`-only Active/Removed toggling, and confirmation-gated permanent removal.

### Full Financial Ledger & Transparency Features (`F-04` – `F-10`)
- **Collection Drive Management (`F-04`):** Treasurer CRUD for `collection_drives` with per-student target amounts (`BR-06`), `ACTIVE`/`CLOSED` status toggling (`BR-07`), deadlines, and restricted deletion when linked transactions exist (`BR-16`).
- **Cash Payment Logging & Partial Deductions (`F-05`):** Ledger logging of physical cash installments (`payments`) with automatic partial-payment deduction arithmetic, Paid/Partial/Pending standing computation, and atomic overpayment prevention (`BR-08`, `BR-09`).
- **Transaction Void & Correction (`F-06`):** Auditable payment editing and voiding (`status = 'VOID'`, `BR-10`, `BR-11`) that preserves historical audit records with mandatory void reasons, prevents negative available balances (`BR-13`), and recalculates arrears immediately.
- **Disbursement Logging & Expense Categorization (`F-07`):** Outward expense tracking (`disbursements` & `expense_categories`) enforcing positive amounts (`BR-12`), available cash balance limits (`BR-13`), and active category foreign keys (`BR-15`).
- **Receipt Image Vault (`F-08`):** Mandatory PNG/JPEG receipt upload validated by extension, file size (max 5 MB), and binary magic bytes (`BR-14`). Receipt images are persisted in PostgreSQL (`BYTEA`) to survive Render free-tier container restarts and served through an RBAC/IDOR-protected endpoint with an interactive modal viewer.
- **Public Transparency Dashboard & Personal Payment History (`F-09`):** Read-only member interface displaying personal standing, aggregate fund balances, collection progress bars, Paid/Partial/Pending status filters, category-filtered disbursement audit feeds, categorized disbursement breakdown bars, receipt inspection, and cross-section personal payment history.
- **Semester Financial Ledger Summary & CSV Export (`F-10`):** Multi-table section audit summary compiling expected totals, collections, student arrears, disbursements, and net cash on hand, with formula-sanitized CSV ledger download.

### Security & PD3 Hardening Controls
- Environment-driven `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, and `CSRF_TRUSTED_ORIGINS` (with fail-fast `SECRET_KEY` check when `DEBUG=False`).
- Production HTTPS & header hardening: `SECURE_PROXY_SSL_HEADER`, `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `HttpOnly` & `SameSite=Lax` cookies, `X_FRAME_OPTIONS=DENY`, `SECURE_CONTENT_TYPE_NOSNIFF`, `SECURE_REFERRER_POLICY=same-origin`, and HSTS.
- Custom `403`, `404`, and standalone `500` error pages (no Django debug tracebacks in production).
- 100% Django ORM (no raw SQL, no `|safe` on user input), `transaction.atomic()` + `select_for_update()` locking, PRG redirects, signed-cookie `HttpOnly` sessions, `psycopg-pool` TLS connection pooling, `LocMemCache` category caching with signal invalidation, `defer('receipt_image_data')`, and N+1 query optimization.

---

## 4. Test Accounts (Live Deployment)

Use these verified test accounts on [https://ambagledger-solinap-karlcyrus-g1.onrender.com](https://ambagledger-solinap-karlcyrus-g1.onrender.com) (test passwords only — no personal credentials):

| Role | Email | Test Password | Sample Scope Included |
| --- | --- | --- | --- |
| **Treasurer** (`TREASURER`) | `treasurer.test@cit.edu` | `heartmagsaysay` | Manages `CSIT327-G1`, `CSIT340 - G1`, and `CSIT111` with 3 collection drives, 11 cash payments (including partial, full, and voided entries), 4 receipt-backed disbursements, and CSV reports |
| **Member** (`MEMBER`) | `member.test@cit.edu` | `jammagsaysay` | Enrolled in `CSIT327-G1` and `CSIT340 - G1` with read-only transparency dashboards, personal payment standing/history, and modal receipt inspection |

---

## 5. Deployment Architecture

```text
Browser (Public HTTPS)
        │
        ▼
Render Web Service (Free Tier, deployed from `main`)
  ├── Reverse Proxy (TLS / X-Forwarded-Proto: https)
  ├── Gunicorn WSGI Server (config.wsgi:application)
  ├── WhiteNoise Middleware (Compressed Manifest Static Assets)
  └── Django 5.2 Application (accounts, sections, ledger)
        │
        ▼  PostgreSQL Wire Protocol (SSL mode: require)
Supabase Hosted PostgreSQL 17.11 (IPv4 Session Pooler)
  └── 7 Domain Tables (users, sections, section_members,
      collection_drives, payments, expense_categories, disbursements)
      + Persisted PNG/JPEG Receipt Vault (BYTEA)
```

---

## 6. Required Environment Variables

See [.env.example](.env.example) for a clean template. Configure these variables in `.env` (local development) or in the Render **Environment** tab (production). Never commit real secrets.

| Variable | Description | Example / Placeholder |
| --- | --- | --- |
| `SECRET_KEY` | Django cryptographic secret key (required when `DEBUG=False`) | `<generate-50-char-random-secret>` |
| `DEBUG` | Enable debug mode (`False` in production, `True` locally) | `False` |
| `ALLOWED_HOSTS` | Comma-separated allowed hostnames (Render's `RENDER_EXTERNAL_HOSTNAME` is also auto-added) | `ambagledger-solinap-karlcyrus-g1.onrender.com` |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated HTTPS origins trusted for CSRF (auto-populated from `RENDER_EXTERNAL_HOSTNAME` on Render) | `https://ambagledger-solinap-karlcyrus-g1.onrender.com` |
| `DB_NAME` | Hosted PostgreSQL database name | `postgres` |
| `DB_USER` | Supabase Session Pooler database user | `postgres.<your-project-ref>` |
| `DB_PASSWORD` | Hosted PostgreSQL password | `<your-supabase-db-password>` |
| `DB_HOST` | Supabase IPv4 Session Pooler host | `aws-1-ap-southeast-1.pooler.supabase.com` |
| `DB_PORT` | PostgreSQL port | `5432` |
| `DB_SSLMODE` | SSL mode enforced for PostgreSQL connection | `require` |

---

## 7. Production Deployment Steps Followed (Render + Supabase)

1. **Database Provisioning (Supabase):** Provisioned a hosted PostgreSQL database on Supabase and used the IPv4-compatible **Session Pooler** connection settings (`port 5432`, `sslmode=require`) for full compatibility with Render's IPv4 egress.
2. **Production Configuration (`deploy/production-settings`):**
   - Added `gunicorn==27.0.1` and `whitenoise==6.12.0` to `requirements.txt`.
   - Configured `STATIC_URL = '/static/'`, `STATIC_ROOT = BASE_DIR / 'staticfiles'`, `WhiteNoiseMiddleware`, and `CompressedManifestStaticFilesStorage` in `config/settings.py`.
   - Enabled `CSRF_TRUSTED_ORIGINS`, `SECURE_PROXY_SSL_HEADER`, `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, and HSTS when `DEBUG=False`.
   - Added executable `build.sh` (`pip install`, `collectstatic --noinput`, `migrate --noinput`) and `Procfile`.
3. **GitHub Branch Promotion:** Merged `feature/ledger-full-implementation` (PR #14) and `deploy/production-settings` (PR #15) into `develop`, then merged `develop` into `main` (PR #16).
4. **Render Web Service Setup:**
   - Created a new Render Free Web Service linked to `Mcbronwyn/AmbagLedger-Solinap-KarlCyrus-G1` on branch **`main`**.
   - **Build Command:** `bash build.sh`
   - **Start Command:** `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`
   - Added all production environment variables (`DEBUG=False`, `SECRET_KEY`, `DB_*`) in Render's Environment settings.
5. **Live Verification:** Verified public HTTPS access, HSTS/security headers, WhiteNoise static assets, custom `404` page, Treasurer and Member authentication, full CRUD persistence on Supabase PostgreSQL, receipt PNG vault serving, CSV export, and RBAC/IDOR `403` enforcement against `https://ambagledger-solinap-karlcyrus-g1.onrender.com`.

---

## 8. Database, Migrations & Static Files

- **Database Engine:** `django.db.backends.postgresql` with Django 5.2 native `psycopg-pool` connection pooling (`min_size=1`, `max_size=4`, TCP keepalives, `sslmode=require`), HMAC-signed `HttpOnly` cookie sessions (`signed_cookies`), and `LocMemCache` for expense categories.
- **Apply Migrations:**
  ```bash
  python manage.py migrate
  ```
  Migrations include `accounts.0001_initial`, `sections.0001`–`0004` (including CheckConstraints and composite indexes), and `ledger.0001`–`0003` (including 6 seeded default expense categories and composite performance indexes).
- **Collect Static Files:**
  ```bash
  python manage.py collectstatic --noinput
  ```
  WhiteNoise compresses and fingerprints static files into `staticfiles/` and serves them directly from Gunicorn in production.

---

## 9. Local Development Setup

### 1. Clone the Repository
```bash
git clone https://github.com/Mcbronwyn/AmbagLedger-Solinap-KarlCyrus-G1.git
cd AmbagLedger-Solinap-KarlCyrus-G1
```

### 2. Create and Activate a Virtual Environment
**Windows (PowerShell / CMD):**
```cmd
python -m venv venv
venv\Scripts\activate
```
**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure `.env`
Copy `.env.example` to `.env`, set `DEBUG=True` for local HTTP development, and provide your PostgreSQL credentials.

### 5. Migrate & Run Locally
```bash
python manage.py migrate
python manage.py runserver
```
Open `http://127.0.0.1:8000/` in your browser.

### 6. Run Automated Test Suite
Runs all **44 automated tests** across `accounts`, `sections`, and `ledger` using an isolated in-memory test database (never modifies hosted Supabase data):
```bash
python manage.py test -v 2
```
