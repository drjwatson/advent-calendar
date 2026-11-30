-- Run once in the Supabase SQL editor. Re-running leaves existing progress intact.
begin;

create table if not exists public.advent_progress (
    id integer primary key check (id = 1),
    state jsonb not null default '{}'::jsonb check (jsonb_typeof(state) = 'object'),
    revision bigint not null default 0 check (revision >= 0)
);

alter table public.advent_progress enable row level security;
revoke all on table public.advent_progress from public, anon, authenticated, service_role;
grant select, update on table public.advent_progress to service_role;

insert into public.advent_progress (id) values (1) on conflict (id) do nothing;

commit;