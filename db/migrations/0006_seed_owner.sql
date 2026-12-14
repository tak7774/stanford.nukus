-- 0006 — Seed data: the first owner. Plain PostgreSQL. Run with psql:
--
--   psql "$DATABASE_URL" -v owner_email=you@example.com -f db/migrations/0006_seed_owner.sql
--
-- Roles are a fixed list, not a table: 'owner' and 'editor' (shown as «Сотрудник / Staff»).
-- This only adds the staff_roles row. The login itself is a Django user with the
-- same email; create it with:
--   python backend/manage.py createsuperuser      (a superuser also counts as owner)
-- After that, add everyone else from admin.html → «Сотрудники · Staff».

insert into staff_roles (email, role)
select lower(:'owner_email'), 'owner'
where not exists (select 1 from staff_roles where lower(email) = lower(:'owner_email'));
