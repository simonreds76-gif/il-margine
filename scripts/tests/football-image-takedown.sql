-- Disposable test only. The production maintenance job only runs the read-only schema check.
begin;
set local role service_role;
insert into public.football_image_takedowns (id, version)
values ('IMP-000001', 'abcd1234abcd') on conflict (id) do nothing;
insert into public.football_image_takedowns (id, version)
values ('IMP-000001', 'ffff1234ffff') on conflict (id) do nothing;
do $$
begin
  if (select version from public.football_image_takedowns where id = 'IMP-000001')
      is distinct from 'abcd1234abcd' then
    raise exception 'Retry changed the original takedown';
  end if;
  begin
    insert into public.football_image_takedowns (id, version)
    values ('IMP-*', 'abcd1234abcd');
    raise exception 'A wildcard ID was accepted';
  exception when check_violation then
    null;
  end;
end $$;
rollback;
