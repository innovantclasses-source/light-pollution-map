-- Run once in Supabase: SQL Editor > New query > paste > Run
create table if not exists public.observations (
  id text primary key,
  created_at timestamptz not null default now(),
  region_state text not null,
  area_id text not null,
  area_name text not null,
  observer text not null,
  observed_at text not null,
  kind text not null check (kind in ('sky','skyline')),
  cloud text,
  moon integer,
  nelm real,
  stars integer,
  bg_index real,
  exposure real,
  iso real,
  fnumber real,
  photo_hash text unique not null,
  image_path text not null,
  status text not null default 'pending' check (status in ('pending','approved','rejected')),
  counts integer not null default 0,
  reasons text
);

alter table public.observations enable row level security;   -- no public policies on purpose
revoke all on public.observations from anon, authenticated;
grant select, insert, update, delete on public.observations to service_role;

-- Private bucket for the images
insert into storage.buckets (id, name, public) values ('sky-photos', 'sky-photos', false)
on conflict (id) do nothing;
