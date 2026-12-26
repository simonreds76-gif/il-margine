-- Run against a disposable database after the migration.
begin;
do $$
declare
  item text := 'IMP-000001/1';
  token uuid;
  permit jsonb;
  deadline bigint;
  ms bigint := floor(extract(epoch from clock_timestamp())*1000);
begin
  assert not has_function_privilege('anon','public.football_image_begin(text)','execute');
  assert not has_function_privilege('authenticated','public.football_image_finish(text,uuid,text)','execute');
  assert has_function_privilege('service_role','public.football_image_begin(text)','execute');

  token := (public.football_image_begin(item)->>'lease')::uuid;
  assert token is not null and public.football_image_begin(item) = '{"busy":true}'::jsonb;
  deadline := public.football_image_finish(item,token,'missing');
  assert deadline between ms+604799000 and ms+604805000;
  assert (public.football_image_begin(item)->>'retry_at')::bigint = deadline;
  update public.football_image_wait set retry_at=clock_timestamp()-interval '1 second' where image_key=item;
  assert public.football_image_begin(item) ? 'lease';

  for i in 2..50 loop
    item := 'IMP-' || lpad(i::text,6,'0') || '/1';
    token := (public.football_image_begin(item)->>'lease')::uuid;
    perform public.football_image_finish(item,token,case when i<=26 then 'temporary' else 'ready' end);
  end loop;
  item := 'IMP-000051/1';
  token := (public.football_image_begin(item)->>'lease')::uuid;
  assert token is not null, '25 temporary failures in 50 must allow a fetch';
  perform public.football_image_finish(item,token,'temporary');
  permit := public.football_image_begin('IMP-000052/1');
  ms := floor(extract(epoch from clock_timestamp())*1000);
  assert (permit->>'retry_at')::bigint between ms+3599000 and ms+3601000;
  update public.football_image_health set paused_until=clock_timestamp()-interval '1 second';
  assert public.football_image_begin('IMP-000052/1') ? 'lease';
end $$;
rollback;
