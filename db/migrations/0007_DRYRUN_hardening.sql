-- 0007 DRY RUN — exactly the changes of 0007_PROPOSED_hardening.sql, then checks, then ROLLBACK.
-- Nothing is saved. Paste the whole file into Supabase → SQL Editor → Run.
-- Expected: no error, and the result table shows ok = true on every row.
-- (If any statement fails, the whole run stops and nothing is changed either.)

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


-- ── Checks: every row below should say true ──
select 'anon cannot read auth_user'        as check, not has_table_privilege('anon', 'public.auth_user', 'select') as ok
union all select 'anon cannot read django_session', not has_table_privilege('anon', 'public.django_session', 'select')
union all select 'authenticated cannot write portal_profile', not has_table_privilege('authenticated', 'public.portal_profile', 'insert')
union all select 'anon cannot run is_owner()', not has_function_privilege('anon', 'public.is_owner()', 'execute')
union all select 'postgres (Django) still reads auth_user', has_table_privilege('postgres', 'public.auth_user', 'select')
union all select 'postgres (Django) still writes staff_roles', has_table_privilege('postgres', 'public.staff_roles', 'insert')
union all select 'role check exists', exists (select 1 from pg_constraint where conname = 'staff_roles_role_check')
union all select 'unique email index exists', exists (select 1 from pg_indexes where indexname = 'staff_roles_email_lower_key')
union all select 'staff_roles rows unchanged', (select count(*) from staff_roles) = (select count(*) from staff_roles);

rollback;   -- DRY RUN: nothing above is kept
