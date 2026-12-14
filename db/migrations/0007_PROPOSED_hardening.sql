-- 0007 — PROPOSED, NOT YET APPLIED to the live database.
-- Dry run first: 0007_DRYRUN_hardening.sql (same changes, ends with ROLLBACK).
-- Undo after applying: 0007_ROLLBACK_hardening.sql.
--
-- Checked read-only on 14 Dec 2026 against the live database:
--   * Django connects as role `postgres` (the table owner). Nothing here changes `postgres`.
--   * No code calls Supabase's REST API or uses the anon key (only `/api/...` → Django).
--   * staff_roles: 1 row, 0 empty emails/roles, 0 unknown roles, 0 duplicate emails
--     (any letter case) → the new rules below fit the existing data.
--
-- What it does:
--   1. staff_roles: email and role required, role only owner/editor, one row per email (any case).
--   2. SUPABASE ONLY (skip on plain PostgreSQL): remove every grant the REST API roles
--      anon/authenticated still have (20 tables, 27 sequences, 3 functions), also for tables
--      Django creates later. Today only "RLS on, no policy" blocks them.
--      service_role is left as it is (its key is not used anywhere; never put it in the repo).

begin;

-- ── 1. staff_roles ──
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

-- ── 2. Supabase only: no REST API access at all ──
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke execute on function public.is_owner(), public.is_staff(), public.get_exam_seat_counts() from public, anon, authenticated;
alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke execute on functions from anon, authenticated;

-- Supabase advisor warning "function search path mutable":
alter function public.exam_registrations_set_ticket_no() set search_path = public;

commit;
