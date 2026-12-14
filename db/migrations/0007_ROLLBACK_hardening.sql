-- 0007 ROLLBACK — puts the database back exactly as it was before 0007 (state recorded 14 Dec 2026).
-- Use only if something breaks after applying 0007. Supabase → SQL Editor → Run.
--
-- Note: this re-opens the REST API grants. Tables stay protected by "RLS on, no policy",
-- exactly as before 0007.

begin;

-- ── 2. Grants back for anon/authenticated (the 20 tables that had them; the other 6 —
--       staff_roles, news, mock_exams, exam_registrations, trial_registrations,
--       analytics_pageviews — had none before 0007 and get none now) ──
grant all on table
  auth_group, auth_group_permissions, auth_permission, auth_user, auth_user_groups,
  auth_user_user_permissions, django_admin_log, django_content_type, django_migrations,
  django_session, gallery_photos, portal_assignment, portal_book, portal_enrollment,
  portal_group, portal_lesson, portal_profile, portal_submission, student_results, teachers
to anon, authenticated;

-- All 27 sequences had usage/select/update for both roles.
grant usage, select, update on all sequences in schema public to anon, authenticated;

grant execute on function public.is_owner(), public.is_staff(), public.get_exam_seat_counts() to public, anon, authenticated;

alter default privileges for role postgres in schema public grant all on tables to anon, authenticated;
alter default privileges for role postgres in schema public grant usage, select, update on sequences to anon, authenticated;
alter default privileges for role postgres in schema public grant execute on functions to anon, authenticated;

alter function public.exam_registrations_set_ticket_no() reset search_path;

-- ── 1. staff_roles back to no extra rules ──
drop index if exists staff_roles_email_lower_key;
alter table staff_roles drop constraint if exists staff_roles_role_check;
alter table staff_roles alter column email drop not null;
alter table staff_roles alter column role drop not null;

commit;
