-- Service-only coordination for Vercel instances. Image bytes stay in the site cache.
create table if not exists public.football_image_wait (
  image_key text primary key, lease uuid, expires_at timestamptz, retry_at timestamptz
);
create table if not exists public.football_image_health (
  singleton boolean primary key check(singleton), recent boolean[] not null default '{}', paused_until timestamptz
);
alter table public.football_image_wait enable row level security;
alter table public.football_image_health enable row level security;
revoke all on public.football_image_wait, public.football_image_health from public, anon, authenticated;
insert into public.football_image_health(singleton) values (true) on conflict do nothing;

create or replace function public.football_image_begin(p_key text) returns jsonb
language plpgsql security definer set search_path = pg_catalog,public as $$
declare t timestamptz:=clock_timestamp(); stop_at timestamptz; current_row public.football_image_wait; token uuid;
begin
  if p_key !~ '^(IMP-[0-9]{6}|IMC-[0-9]{5}|IML-[0-9]{4})/[a-z0-9]+$' then raise exception 'Invalid image key'; end if;
  perform pg_advisory_xact_lock(hashtextextended(p_key,0));
  select paused_until into stop_at from public.football_image_health where singleton;
  select * into current_row from public.football_image_wait where image_key=p_key;
  stop_at:=greatest(stop_at,current_row.retry_at);
  if stop_at>t then return jsonb_build_object('retry_at',floor(extract(epoch from stop_at)*1000)); end if;
  if current_row.expires_at>t then return jsonb_build_object('busy',true); end if;
  token:=gen_random_uuid();
  insert into public.football_image_wait(image_key,lease,expires_at) values(p_key,token,t+interval '12 seconds')
    on conflict(image_key) do update set lease=excluded.lease, expires_at=excluded.expires_at,retry_at=null;
  return jsonb_build_object('lease',token);
end $$;

create or replace function public.football_image_finish(p_key text,p_lease uuid,p_state text) returns bigint
language plpgsql security definer set search_path = pg_catalog,public as $$
declare t timestamptz:=clock_timestamp(); deadline timestamptz; last50 boolean[]; pause_end timestamptz; failures int;
begin
  if p_state not in ('missing','temporary','ready') or p_state is null then raise exception 'Invalid image result'; end if;
  perform pg_advisory_xact_lock(hashtextextended(p_key,0));
  deadline:=case p_state when 'missing' then t+interval '7 days' when 'temporary' then t+interval '1 hour' else t end;
  update public.football_image_wait set lease=null, expires_at=case when p_state='ready' then t+interval '2 seconds' end,
    retry_at=deadline where image_key=p_key and lease=p_lease;
  if not found then raise exception 'Expired image lease'; end if;
  select recent,paused_until into last50,pause_end from public.football_image_health where singleton for update;
  if pause_end is not null and pause_end<=t then last50:='{}'; pause_end:=null; end if;
  select array(select v from unnest(array_prepend(p_state='temporary',last50)) with ordinality as s(v,n)
               order by n limit 50) into last50;
  select count(*) into failures from unnest(last50) v where v;
  if cardinality(last50) = 50 and failures > 25 and pause_end is null then pause_end:=t+interval '1 hour'; end if;
  update public.football_image_health set recent=last50,paused_until=pause_end where singleton;
  return floor(extract(epoch from greatest(deadline,pause_end))*1000)::bigint;
end $$;
revoke all on function public.football_image_begin(text), public.football_image_finish(text,uuid,text) from public, anon, authenticated;
grant execute on function public.football_image_begin(text), public.football_image_finish(text,uuid,text) to service_role;
