-- Stop assigning administrative privileges on signup. Existing roles remain explicit records.
drop trigger if exists on_auth_user_created_admin on auth.users;
drop function if exists public.handle_admin_role();

create or replace function public.has_role(_user_id uuid, _role public.app_role)
returns boolean language sql stable security definer set search_path = ''
as $$
  select _user_id = auth.uid() and exists (
    select 1 from public.user_roles where user_id = _user_id and role = _role
  )
$$;
revoke execute on function public.has_role(uuid, public.app_role) from public, anon;
grant execute on function public.has_role(uuid, public.app_role) to authenticated;

revoke insert, update, delete on public.user_roles from anon, authenticated;
revoke insert, update on public.profiles from anon, authenticated;
grant update (full_name) on public.profiles to authenticated;

create table if not exists public.predicciones (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now(),
  user_id uuid not null references auth.users(id) on delete cascade,
  user_email text,
  origen text not null,
  consulta text,
  respuesta text,
  equipo_local text,
  equipo_visitante text,
  prob_local numeric,
  prob_empate numeric,
  prob_visitante numeric,
  marcador_probable text,
  goles_esperados_local numeric,
  goles_esperados_visitante numeric,
  ambos_marcan numeric,
  over_2_5 numeric,
  recomendacion text,
  apuesta_sugerida text,
  confianza text,
  veredicto text
);
create index if not exists predicciones_usuario_fecha_idx
  on public.predicciones (user_id, created_at desc);
create index if not exists predicciones_fecha_idx on public.predicciones (created_at desc);
alter table public.predicciones enable row level security;
revoke all on public.predicciones from public, anon, authenticated;
grant select on public.predicciones to authenticated;
grant select, insert on public.predicciones to service_role;
-- Replace previous read policies so a permissive legacy policy cannot bypass ownership.
do $$
declare politica record;
begin
  for politica in
    select policyname from pg_policies
    where schemaname = 'public' and tablename = 'predicciones' and cmd in ('SELECT', 'ALL')
  loop
    execute format('drop policy %I on public.predicciones', politica.policyname);
  end loop;
end
$$;
create policy historial_propietario on public.predicciones
  for select to authenticated using ((select auth.uid()) = user_id);
