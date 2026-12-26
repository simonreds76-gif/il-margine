-- Run as part of the migration and again through a read-only connection after commit.
do $$
declare
  target regclass := to_regclass('public.football_image_takedowns');
  role_name text;
begin
  if target is null
     or not exists (select 1 from pg_class where oid = target and relrowsecurity)
     or not exists (
        select 1 from pg_constraint
        where conrelid = target and contype = 'p' and pg_get_constraintdef(oid) = 'PRIMARY KEY (id)'
     )
     or (select count(*) from pg_attribute where attrelid = target and attnotnull
         and ((attname in ('id', 'version') and atttypid = 'text'::regtype)
           or (attname = 'created_at' and atttypid = 'timestamptz'::regtype))) <> 3
  then
    raise exception 'Football image takedown table is missing or invalid';
  end if;

  foreach role_name in array array['anon', 'authenticated'] loop
    if has_table_privilege(role_name, target, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')
      or has_any_column_privilege(role_name, target, 'SELECT, INSERT, UPDATE, REFERENCES')
    then
      raise exception 'Football image takedown access is too broad for %', role_name;
    end if;
  end loop;
  if not has_table_privilege('service_role', target, 'SELECT')
     or not has_table_privilege('service_role', target, 'INSERT')
     or has_table_privilege('service_role', target, 'UPDATE, DELETE, TRUNCATE')
     or has_any_column_privilege('service_role', target, 'UPDATE')
  then
    raise exception 'Football image takedown service must have append-only access';
  end if;
end $$;
