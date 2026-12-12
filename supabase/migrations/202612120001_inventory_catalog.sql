-- Apply in the Supabase SQL Editor. Do not expose a service_role key to the desktop app.
create table if not exists public.inventory_members (
    user_id uuid primary key references auth.users(id) on delete cascade,
    added_at timestamptz not null default now()
);

alter table public.inventory_members enable row level security;
revoke all on public.inventory_members from public, anon, authenticated;

create or replace function public.is_inventory_member()
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
    select exists (
        select 1
        from public.inventory_members
        where user_id = auth.uid()
    );
$$;

revoke all on function public.is_inventory_member() from public, anon;
grant execute on function public.is_inventory_member() to authenticated;

create or replace function public.check_inventory_access()
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if auth.uid() is null or not public.is_inventory_member() then
        raise exception 'Esta cuenta no está autorizada para acceder al inventario'
            using errcode = '42501';
    end if;
    return true;
end;
$$;

revoke all on function public.check_inventory_access() from public, anon;
grant execute on function public.check_inventory_access() to authenticated;

create table if not exists public.inventory_catalog (
    id text primary key check (id = 'catalog'),
    version uuid not null default gen_random_uuid(),
    items jsonb not null check (jsonb_typeof(items) = 'array'),
    updated_at timestamptz not null default now(),
    updated_by uuid not null references auth.users(id)
);

alter table public.inventory_catalog enable row level security;
revoke all on public.inventory_catalog from public, anon, authenticated;
grant select on public.inventory_catalog to authenticated;

drop policy if exists "Members read shared inventory" on public.inventory_catalog;
create policy "Members read shared inventory"
    on public.inventory_catalog for select to authenticated
    using (public.is_inventory_member());

create or replace function public.replace_inventory(new_items jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    saved public.inventory_catalog;
begin
    if auth.uid() is null or not public.is_inventory_member() then
        raise exception 'Este usuario no tiene acceso al inventario compartido'
            using errcode = '42501';
    end if;
    if new_items is null or jsonb_typeof(new_items) <> 'array' then
        raise exception 'El inventario debe ser una lista de productos';
    end if;
    if jsonb_array_length(new_items) > 50000 or pg_column_size(new_items) > 10485760 then
        raise exception 'El inventario supera los límites permitidos';
    end if;
    if exists (
        select 1
        from jsonb_array_elements(new_items) as product(item)
        where jsonb_typeof(item) <> 'object'
           or jsonb_typeof(item -> 'code') is distinct from 'string'
           or jsonb_typeof(item -> 'name') is distinct from 'string'
           or jsonb_typeof(item -> 'price') is distinct from 'string'
           or jsonb_typeof(item -> 'quantity') is distinct from 'string'
           or jsonb_typeof(item -> 'category') is distinct from 'string'
           or jsonb_typeof(item -> 'size') is distinct from 'string'
           or btrim(item ->> 'code') = ''
           or btrim(item ->> 'name') = ''
           or char_length(item ->> 'code') > 160
           or char_length(item ->> 'name') > 500
           or char_length(item ->> 'price') > 80
           or char_length(item ->> 'quantity') > 80
           or char_length(item ->> 'category') > 200
           or char_length(item ->> 'size') > 80
    ) then
        raise exception 'Un producto no cumple el formato esperado';
    end if;
    if exists (
        select 1
        from jsonb_array_elements(new_items) as product(item)
        group by lower(item ->> 'code')
        having count(*) > 1
    ) then
        raise exception 'El inventario contiene códigos duplicados';
    end if;

    insert into public.inventory_catalog (id, items, updated_by)
    values ('catalog', new_items, auth.uid())
    on conflict (id) do update
       set items = excluded.items,
           version = gen_random_uuid(),
           updated_at = now(),
           updated_by = excluded.updated_by
    returning * into saved;

    return jsonb_build_object(
        'version', saved.version,
        'updated_at', saved.updated_at,
        'updated_by', saved.updated_by
    );
end;
$$;

revoke all on function public.replace_inventory(jsonb) from public, anon;
grant execute on function public.replace_inventory(jsonb) to authenticated;

-- Realtime is optional; the desktop client polls every 15 seconds by default.
