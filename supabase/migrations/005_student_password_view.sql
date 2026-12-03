-- ============================================================
-- 005_student_password_view.sql — encrypted readable copy of mock students'
-- passwords, shown to owners in admin.html (see backend/portal/password_view.py)
-- Run once in Supabase -> SQL Editor BEFORE pushing the new site code.
-- Safe to run more than once. Nothing is deleted.
-- ============================================================
begin;

alter table portal_profile add column if not exists password_view text not null default '';

-- Tell Django this change is already made (same as portal/migrations/0003_profile_password_view.py)
insert into django_migrations (app, name, applied)
select 'portal', '0003_profile_password_view', now()
where not exists (select 1 from django_migrations where app = 'portal' and name = '0003_profile_password_view');

commit;
