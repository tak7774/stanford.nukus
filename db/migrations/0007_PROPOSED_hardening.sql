-- 0007 — PROPOSED, NOT YET APPLIED to the live database. Review, then run once in
-- Supabase → SQL Editor (or psql). Safe to run more than once.
--
-- Nothing on the website depends on it; it adds a second layer of protection:
--   1. staff_roles: role limited to owner/editor, email required and unique (any case).
--      (The Staff page already enforces this in code; this makes the database refuse it too.)
--   2. SUPABASE ONLY (skip on plain PostgreSQL): take away the REST API roles' table
--      grants and function access. Today only "RLS on, no policy" blocks them on the
--      Django tables (auth_user = password hashes, django_session = logins).
--      The site never uses those roles, so nothing breaks.

begin;

-- ── 1. staff_roles (plain PostgreSQL) ──
-- Fails with a clear message if existing rows break a rule; fix those rows first.
do $$
begin
  if exists (select 1 from staff_roles where email is null or role is null or role not in ('owner', 'editor')) then
    raise exception 'staff_roles has rows with an empty email/role or an unknown role: fix them first';
  end if;
  if exists (select lower(email) from staff_roles group by 1 having count(*) > 1) then
    raise exception 'staff_roles has the same email twice: remove the duplicate first';
  end if;
end $$;

alter table staff_roles alter column email set not null;
alter table staff_roles alter column role set not null;
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'staff_roles_role_check') then
    alter table staff_roles add constraint staff_roles_role_check check (role in ('owner', 'editor'));
  end if;
end $$;
create unique index if not exists staff_roles_email_lower_key on staff_roles (lower(email));

-- ── 2. Supabase only: close the unused REST API side door completely ──
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke execute on function public.is_owner(), public.is_staff(), public.get_exam_seat_counts() from public, anon, authenticated;
-- New tables Django creates later get no grants for these roles either.
alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke execute on functions from public, anon, authenticated;

-- Advisor warning "function search path mutable":
alter function public.exam_registrations_set_ticket_no() set search_path = public;

commit;
