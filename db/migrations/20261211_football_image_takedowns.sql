-- Authorized administrators write a permanent, per-identity image block.
create table if not exists public.football_image_takedowns (
    id text primary key check (id ~ '^(IMP-[0-9]{6}|IMC-[0-9]{5}|IML-[0-9]{4})$'),
    version text not null check (version ~ '^[a-f0-9]{12}$'),
    created_at timestamptz not null default now()
);

alter table public.football_image_takedowns enable row level security;
revoke all on public.football_image_takedowns from public, anon, authenticated, service_role;
grant select, insert on public.football_image_takedowns to service_role;
