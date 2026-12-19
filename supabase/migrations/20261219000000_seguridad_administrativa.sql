-- Aplicar únicamente después de verificar el alta TOTP de la cuenta administrativa.
create or replace function public.alegia_sesion_admin_vigente()
returns boolean language sql stable security definer set search_path = ''
as $$
  select coalesce((select auth.jwt()->>'aal') = 'aal2', false)
    and exists (select 1 from public.user_roles where user_id = (select auth.uid()) and role = 'admin')
    and exists (
      select 1 from auth.sessions
      where user_id = (select auth.uid())
        and id = case when (select auth.jwt()->>'session_id') ~* '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
                      then (select auth.jwt()->>'session_id')::uuid end
        and (not_after is null or not_after > now())
    )
$$;
revoke all on function public.alegia_sesion_admin_vigente() from public,anon;
grant execute on function public.alegia_sesion_admin_vigente() to authenticated;

drop policy if exists "Admins can view all roles" on public.user_roles;
create policy roles_admin_aal2 on public.user_roles for select to authenticated
  using ((select public.alegia_sesion_admin_vigente()));
drop policy if exists "Admins can view all profiles" on public.profiles;
create policy profiles_admin_aal2 on public.profiles for select to authenticated
  using ((select public.alegia_sesion_admin_vigente()));

revoke insert, update, delete, truncate, trigger, references on public.user_roles from public,anon,authenticated;
revoke insert, update, delete, truncate, trigger, references on public.profiles from public,anon,authenticated;
grant update(full_name) on public.profiles to authenticated;
revoke all on function public.handle_new_user() from public,anon,authenticated;
revoke all on function public.update_updated_at_column() from public,anon,authenticated;

drop policy if exists "Users can insert their own messages" on public.chat_messages;
create policy chat_cliente_insert on public.chat_messages for insert to authenticated
  with check ((select auth.uid())=user_id and role='user' and length(content) between 1 and 4000);

create schema if not exists alegia_seguridad;
revoke all on schema alegia_seguridad from public,anon,authenticated;
create table alegia_seguridad.edge_uso (
  sujeto uuid not null, ventana smallint not null, inicio bigint not null,
  n integer not null, primary key (sujeto,ventana,inicio)
);
create table alegia_seguridad.edge_reserva (
  id uuid primary key, sujeto uuid not null, vence timestamptz not null
);

create or replace function public.alegia_reservar_chat_edge(usuario uuid)
returns uuid language plpgsql security definer set search_path = ''
as $$
declare
  global_id constant uuid := '00000000-0000-0000-0000-000000000000';
  minuto bigint := floor(extract(epoch from now())/60);
  dia bigint := floor(extract(epoch from now())/86400);
  reserva uuid;
begin
  if usuario is null or usuario=global_id then return null; end if;
  perform pg_advisory_xact_lock(257123, 56185);
  delete from alegia_seguridad.edge_reserva where vence<=now();
  delete from alegia_seguridad.edge_uso where (ventana=1 and inicio<minuto) or (ventana=2 and inicio<dia);
  if (select count(*) from alegia_seguridad.edge_reserva)>=8
      or exists(select 1 from alegia_seguridad.edge_reserva where sujeto=usuario)
      or exists(select 1 from alegia_seguridad.edge_uso where sujeto=usuario and n>=case when ventana=1 then 6 else 40 end)
      or exists(select 1 from alegia_seguridad.edge_uso where sujeto=global_id and n>=case when ventana=1 then 30 else 300 end)
  then return null; end if;
  insert into alegia_seguridad.edge_uso values (usuario,1,minuto,1),(usuario,2,dia,1),(global_id,1,minuto,1),(global_id,2,dia,1)
    on conflict(sujeto,ventana,inicio) do update set n=alegia_seguridad.edge_uso.n+1;
  insert into alegia_seguridad.edge_reserva values (gen_random_uuid(),usuario,now()+interval '2 minutes') returning id into reserva;
  return reserva;
end
$$;

create or replace function public.alegia_liberar_chat_edge(reserva uuid)
returns void language sql security definer set search_path = ''
as $$ delete from alegia_seguridad.edge_reserva where id=reserva $$;

revoke all on function public.alegia_reservar_chat_edge(uuid) from public,anon,authenticated;
revoke all on function public.alegia_liberar_chat_edge(uuid) from public,anon,authenticated;
grant execute on function public.alegia_reservar_chat_edge(uuid) to service_role;
grant execute on function public.alegia_liberar_chat_edge(uuid) to service_role;
