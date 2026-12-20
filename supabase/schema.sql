-- Bubble: banco na nuvem para sincronizar notas entre computadores.
-- Rode uma vez no Supabase: SQL Editor -> New query -> cole tudo -> Run.
-- Pode rodar de novo sem problema: só cria o que ainda não existe.

-- Cada tabela guarda o JSON do app (data), o horário da última edição feita no app
-- (updated, em milissegundos) e se o item foi apagado (deleted), para que a exclusão
-- também chegue nos outros computadores. modified_at é marcado pelo servidor e serve
-- para cada computador baixar só o que mudou desde a última vez.

create table if not exists public.notes (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  id text not null,
  data jsonb not null default '{}'::jsonb,
  updated bigint not null default 0,
  deleted boolean not null default false,
  modified_at timestamptz not null default now(),
  primary key (user_id, id)
);

create table if not exists public.boards (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  id text not null,
  data jsonb not null default '{}'::jsonb,
  updated bigint not null default 0,
  deleted boolean not null default false,
  modified_at timestamptz not null default now(),
  primary key (user_id, id)
);

create table if not exists public.note_versions (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  note_id text not null,
  ts bigint not null,
  data jsonb not null default '{}'::jsonb,
  modified_at timestamptz not null default now(),
  primary key (user_id, note_id, ts)
);

create table if not exists public.user_settings (
  user_id uuid primary key default auth.uid() references auth.users(id) on delete cascade,
  data jsonb not null default '{}'::jsonb,
  updated bigint not null default 0,
  modified_at timestamptz not null default now()
);

create table if not exists public.files (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  id text not null,
  name text not null,
  mime text not null default 'application/octet-stream',
  size bigint not null default 0,
  created bigint not null default 0,
  deleted boolean not null default false,
  modified_at timestamptz not null default now(),
  primary key (user_id, id)
);

-- modified_at sempre com o horário do servidor
create or replace function public.bubble_touch() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.modified_at := now();
  return new;
end $$;

do $$
declare t text;
begin
  foreach t in array array['notes','boards','note_versions','user_settings','files'] loop
    execute format('drop trigger if exists bubble_touch on public.%I', t);
    execute format('create trigger bubble_touch before insert or update on public.%I for each row execute function public.bubble_touch()', t);
    execute format('create index if not exists %I on public.%I (user_id, modified_at)', t || '_modified', t);
  end loop;
end $$;

-- Permissão de uso das tabelas para quem está logado (o RLS abaixo limita às próprias linhas).
grant usage on schema public to authenticated;
grant select, insert, update, delete on public.notes, public.boards, public.note_versions,
  public.user_settings, public.files to authenticated;

-- Privacidade: cada usuário só lê e escreve os próprios dados.
do $$
declare t text;
begin
  foreach t in array array['notes','boards','note_versions','user_settings','files'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists "dono" on public.%I', t);
    execute format('create policy "dono" on public.%I for all to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()))', t);
  end loop;
end $$;

-- Anexos: pasta privada por usuário (anexos/<id do usuário>/...)
insert into storage.buckets (id, name, public, file_size_limit)
values ('anexos', 'anexos', false, 52428800)
on conflict (id) do nothing;

drop policy if exists "anexos do dono" on storage.objects;
create policy "anexos do dono" on storage.objects for all to authenticated
  using (bucket_id = 'anexos' and (storage.foldername(name))[1] = (select auth.uid())::text)
  with check (bucket_id = 'anexos' and (storage.foldername(name))[1] = (select auth.uid())::text);
