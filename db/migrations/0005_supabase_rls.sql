-- 0005 — SUPABASE ONLY. Row Level Security and the old policies, as they are on the live database.
-- On a plain PostgreSQL server (your own VDS) SKIP THIS FILE: see db/README.md.
--
-- Why it exists: Supabase publishes the `public` schema through its REST API
-- (https://<project>.supabase.co/rest/v1/...) to the roles `anon` (anyone with the
-- public anon key) and `authenticated` (anyone signed in to Supabase Auth).
-- The website does NOT use that API any more; Django connects as `postgres`,
-- which bypasses RLS. RLS here is only a lock on that unused side door:
--   * RLS on + no policy  → anon/authenticated can read and change nothing.
--   * The policies below date from the old browser-only admin panel and use auth.jwt()
--     (Supabase Auth). anon/authenticated have no table grants on those five tables,
--     so the policies never let anything through today.

begin;

-- 1. RLS on for every table in public.
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table public.%I enable row level security', t.tablename);
  end loop;
end $$;

-- 2. Helper functions for the old policies (Supabase-specific: auth.jwt()).
create or replace function public.is_staff()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.staff_roles
    where lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
  );
$$;

create or replace function public.is_owner()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.staff_roles
    where lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
      and role = 'owner'
  );
$$;

-- 3. The old policies (all for the `authenticated` role).
drop policy if exists "Staff can read own role" on staff_roles;
create policy "Staff can read own role" on staff_roles for select to authenticated
  using (lower(email) = lower(coalesce(auth.jwt() ->> 'email', '')));
drop policy if exists "Owners can manage staff" on staff_roles;
create policy "Owners can manage staff" on staff_roles for all to authenticated
  using (is_owner()) with check (is_owner());

drop policy if exists "Staff can add news" on news;
create policy "Staff can add news" on news for insert to authenticated with check (is_staff());
drop policy if exists "Staff can edit news" on news;
create policy "Staff can edit news" on news for update to authenticated using (is_staff()) with check (is_staff());
drop policy if exists "Owners can delete news" on news;
create policy "Owners can delete news" on news for delete to authenticated using (is_owner());

drop policy if exists "Staff can add mock exams" on mock_exams;
create policy "Staff can add mock exams" on mock_exams for insert to authenticated with check (is_staff());
drop policy if exists "Staff can edit mock exams" on mock_exams;
create policy "Staff can edit mock exams" on mock_exams for update to authenticated using (is_staff()) with check (is_staff());
drop policy if exists "Owners can delete mock exams" on mock_exams;
create policy "Owners can delete mock exams" on mock_exams for delete to authenticated using (is_owner());

drop policy if exists "Staff can read exam registrations" on exam_registrations;
create policy "Staff can read exam registrations" on exam_registrations for select to authenticated using (is_staff());
drop policy if exists "Staff can edit exam registrations" on exam_registrations;
create policy "Staff can edit exam registrations" on exam_registrations for update to authenticated using (is_staff()) with check (is_staff());
drop policy if exists "Owners can delete exam registrations" on exam_registrations;
create policy "Owners can delete exam registrations" on exam_registrations for delete to authenticated using (is_owner());

drop policy if exists "Staff can read trial registrations" on trial_registrations;
create policy "Staff can read trial registrations" on trial_registrations for select to authenticated using (is_staff());
drop policy if exists "Staff can edit trial registrations" on trial_registrations;
create policy "Staff can edit trial registrations" on trial_registrations for update to authenticated using (is_staff()) with check (is_staff());
drop policy if exists "Owners can delete trial registrations" on trial_registrations;
create policy "Owners can delete trial registrations" on trial_registrations for delete to authenticated using (is_owner());

-- 4. Table grants as they are live: none for anon/authenticated on these five.
revoke all on staff_roles, news, mock_exams, exam_registrations, trial_registrations from anon, authenticated;

commit;
