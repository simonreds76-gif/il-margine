-- Read-only checks, also run in a new connection after the migration commits.
do $$
declare
  table_name text;
  routine regprocedure;
begin
  foreach table_name in array array['football_image_wait','football_image_health'] loop
    if not exists (select 1 from pg_class where oid=to_regclass('public.'||table_name) and relrowsecurity) then
      raise exception 'Missing table or row-level security on %', table_name;
    end if;
  end loop;
  foreach routine in array array[
    to_regprocedure('public.football_image_begin(text)'),
    to_regprocedure('public.football_image_finish(text,uuid,text)')
  ] loop
    if routine is null or not has_function_privilege('service_role',routine,'execute')
       or has_function_privilege('authenticated',routine,'execute') or has_function_privilege('anon',routine,'execute') then
      raise exception 'Image RPC missing or role access incorrect';
    end if;
  end loop;
  if not exists (select 1 from public.football_image_health where singleton) then
    raise exception 'Missing global image health row';
  end if;
end $$;
