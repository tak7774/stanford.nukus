-- 0004 — Database functions and triggers used by the site. Plain PostgreSQL (plpgsql).
-- Matches the live database (December 2026), except that set_ticket_no now pins
-- search_path (the Supabase security advisor warns about it; behaviour is the same).

begin;

-- Refuse a mock registration when the exam is full or closed (also protects
-- against two people taking the last seat at the same moment: the exam row is locked).
create or replace function check_exam_seats()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  v_max    int;
  v_status text;
  v_taken  int;
begin
  if new.exam_id is null then
    return new;
  end if;

  select coalesce(max_seats, 30), status
    into v_max, v_status
  from public.mock_exams
  where id = new.exam_id
  for update;

  if not found then
    raise exception 'EXAM_NOT_FOUND';
  end if;

  if v_status in ('cancelled', 'completed') then
    raise exception 'EXAM_CLOSED';
  end if;

  select count(*) into v_taken
  from public.exam_registrations
  where exam_id = new.exam_id;

  if v_taken >= v_max then
    raise exception 'EXAM_FULL';
  end if;

  return new;
end;
$$;

-- Ticket number = ST-<year>-MOCK-<id padded to 4+ digits>, e.g. ST-2026-MOCK-0042.
create or replace function exam_registrations_set_ticket_no()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  if new.ticket_no is null then
    new.ticket_no := 'ST-'
      || to_char(coalesce(new.registered_at, now()) at time zone 'Asia/Tashkent', 'YYYY')
      || '-MOCK-'
      || lpad(new.id::text, greatest(4, length(new.id::text)), '0');
  end if;
  return new;
end;
$$;

-- Seats taken per exam (left over from the old browser-only site; the Django API counts itself).
create or replace function get_exam_seat_counts()
returns table (exam_id bigint, registered integer)
language sql
stable
security definer
set search_path = public
as $$
  select r.exam_id::bigint, count(*)::int
  from public.exam_registrations r
  where r.exam_id is not null
  group by r.exam_id;
$$;

drop trigger if exists exam_seats_guard on exam_registrations;
create trigger exam_seats_guard
  before insert on exam_registrations
  for each row execute function check_exam_seats();

drop trigger if exists exam_registrations_ticket_no on exam_registrations;
create trigger exam_registrations_ticket_no
  before insert on exam_registrations
  for each row execute function exam_registrations_set_ticket_no();

commit;
