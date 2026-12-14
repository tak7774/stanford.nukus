# Database as code

Plain-SQL description of the whole database, so it can be rebuilt on any PostgreSQL
server (for example your own VDS with Docker) without the Supabase dashboard.

Taken from the live Supabase database on 14 December 2026 (read-only inspection).

| File | What | Plain PostgreSQL? |
|---|---|---|
| `0001_django_framework.sql` | Django tables: `auth_user` (all logins), permissions, sessions, admin log | yes |
| `0002_site_tables.sql` | Site tables: `staff_roles`, `mock_exams`, `exam_registrations`, `news`, `trial_registrations`, `student_results`, `teachers`, `analytics_pageviews`, `gallery_photos` | yes |
| `0003_portal_tables.sql` | Student/teacher portal tables (`portal_*`) | yes |
| `0004_functions_triggers.sql` | Seat limit trigger, ticket number trigger, seat count function | yes |
| `0005_supabase_rls.sql` | RLS + the old Supabase Auth policies | **Supabase only — skip** |
| `0006_seed_owner.sql` | First owner row in `staff_roles` | yes (psql) |
| `0007_PROPOSED_hardening.sql` | Extra safety: CHECK/UNIQUE on `staff_roles`; Supabase: remove REST API grants | **not applied yet** — part 1 yes, part 2 Supabase only |

Run in order. Every file can run more than once (`if not exists`, `create or replace`).

## How the app uses the database

```
browser (admin.html, mock.html, portal.html)
   │  /api/...  (cookie session, CSRF)
   ▼
Django on Vercel (backend/)          ← all permission checks happen here
   │  DATABASE_URL, user "postgres"
   ▼
PostgreSQL (today: Supabase)
```

* **Logins** are Django users (`auth_user`, PBKDF2 password hashes). Supabase Auth is *not* used.
* **Admin roles**: a row in `staff_roles` with the user's email → `owner` or `editor`.
  A Django superuser counts as owner. `auth_user.is_active = false` = account disabled.
* **Who may do what** is decided in Python: `backend/core/permissions.py` and, for the
  Staff page, `backend/core/staff_rules.py` (no Django inside — reusable in FastAPI).

## What is Supabase-specific

| Thing | Where | On plain PostgreSQL |
|---|---|---|
| Roles `anon`, `authenticated`, `service_role` | Supabase creates them | They don't exist. Skip `0005` and part 2 of `0007`. |
| `auth` schema, `auth.jwt()`, `auth.uid()` | Only in `0005` (`is_staff()`, `is_owner()`, policies) | Not needed. The app never calls them. |
| Row Level Security | `0005` | Not needed: no public REST API exists. The app connects as one database user and checks permissions in Python. (You *may* keep RLS on; the table owner bypasses it.) |
| REST API (`/rest/v1`) + anon key | Supabase feature | Doesn't exist. |
| Connection pooler (port 6543) | `DATABASE_URL` | Connect directly (port 5432). `DISABLE_SERVER_SIDE_CURSORS` in `settings.py` can stay. |
| `sslmode=require` | `backend/config/settings.py` | Keep if the database is on another machine; for a database in the same Docker network set `sslmode` to `disable`/`prefer`. |

Everything else (`generated … as identity`, `timestamptz`, `bytea`, `numeric`, plpgsql
triggers) is standard PostgreSQL 13+.

## Moving to your own server

Recommended: **copy schema and data in one go**, then point the app at the new database.

```bash
# 1. Dump from Supabase (Settings → Database → connection string, *direct* connection, port 5432)
pg_dump "postgresql://postgres:...@db.<project>.supabase.co:5432/postgres" \
  --schema=public --no-owner --no-privileges --format=custom -f stanford.dump

# 2. Restore on the VDS
createdb stanford
pg_restore --no-owner --dbname=stanford stanford.dump
#    (RLS flags and the old policies come along; they are harmless. To drop them:
#     ALTER TABLE ... DISABLE ROW LEVEL SECURITY; DROP POLICY ...; DROP FUNCTION is_staff(), is_owner();)

# 3. Point the app at it
DATABASE_URL=postgresql://stanford:...@localhost:5432/stanford
```

Starting **empty** instead (new install, no data):

```bash
psql "$DATABASE_URL" -f db/migrations/0001_django_framework.sql
psql "$DATABASE_URL" -f db/migrations/0002_site_tables.sql
psql "$DATABASE_URL" -f db/migrations/0003_portal_tables.sql
psql "$DATABASE_URL" -f db/migrations/0004_functions_triggers.sql
psql "$DATABASE_URL" -v owner_email=you@example.com -f db/migrations/0006_seed_owner.sql
cd backend && python manage.py migrate --fake     # tell Django the tables already exist
python manage.py createsuperuser                  # your login (same email as the seed)
```

Or skip the SQL files and let Django build everything: `python manage.py migrate`.
Django's migrations (`backend/*/migrations/`) remain the source of truth for the app;
these SQL files are the readable, tool-independent copy. When a Django migration
changes the schema, update the matching file here too.

## Rules

* Never run SQL on the live database without reviewing it first.
* `0007` is a proposal: read it, then run it yourself in Supabase → SQL Editor.
* The Supabase `service_role` key is not used anywhere and must never be put in the repo
  or in frontend files.
