-- Registro de asignaciones de clientes: cada vez que se crea un cliente o cambia su ejecutivo queda anotado quién lo tenía, a quién pasó y en qué estado estaba ANTES del cambio.
-- Lo hace la base de datos (un disparador), así que cubre la carga de Excel, «Repartir», la asignación manual, el formulario, el chatbot y los cambios hechos a mano en Supabase.
-- No modifica ningún cliente. Registra desde que se ejecuta (no incluye lo anterior). Se puede correr más de una vez.
-- Si el registro fallara: un cliente nuevo se crea igual (no se pierde el interesado); una reasignación NO se hace (no hay cambios de ejecutivo sin rastro).

-- A. La tabla
create table if not exists public."LogAsignacionCliente" (
  id                  bigserial primary key,
  creado_en           timestamptz not null default now(),
  cliente_id          bigint not null,        -- sin llave foránea a propósito: el registro se conserva aunque se borre el cliente o el ejecutivo
  rut                 text,
  estado              text not null check (estado in ('nuevo', 'reasignado')),      -- estado propio de este registro
  origen_id           uuid,
  origen              text,                   -- ejecutivo que lo tenía (vacío: nadie)
  destino_id          uuid,
  destino             text,                   -- ejecutivo que lo recibe (vacío: quedó sin asignar)
  estado_gestion      text,                   -- en «reasignado»: el que tenía ANTES del cambio
  estado_cliente      text,                   -- Cliente.estado_crm (en «reasignado», el de antes)
  primer_wtsp_en      timestamptz,            -- estas tres columnas son para poder deshacer
  proyecto_id         uuid,
  etapa_tipologia_id  int
);
create index if not exists log_asignacion_cliente_por_cliente on public."LogAsignacionCliente" (cliente_id, creado_en desc);
create index if not exists log_asignacion_cliente_por_fecha   on public."LogAsignacionCliente" (creado_en desc);

-- Cerrada al público (tiene RUT): solo el servidor (clave de servicio) y el panel de Supabase.
alter table public."LogAsignacionCliente" enable row level security;
revoke all on public."LogAsignacionCliente" from anon, authenticated;

-- B. El disparador
create or replace function public.cliente_log_asignacion() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  foto      public."Cliente"%rowtype;   -- cómo estaba el cliente (en uno nuevo, cómo nace)
  tipo      text;
  v_origen  uuid;
begin
  if tg_op = 'INSERT' then
    foto := new;  tipo := 'nuevo';  v_origen := null;
  else
    if new.usuario_id is not distinct from old.usuario_id then
      return null;                      -- mismo ejecutivo: no hay nada que anotar
    end if;
    foto := old;  tipo := 'reasignado';  v_origen := old.usuario_id;
  end if;

  insert into public."LogAsignacionCliente"
    (cliente_id, rut, estado, origen_id, origen, destino_id, destino, estado_gestion, estado_cliente, primer_wtsp_en, proyecto_id, etapa_tipologia_id)
  values
    (new.id, nullif(foto."Rut", ''), tipo,
     v_origen,       (select u.nombre from public."Usuario" u where u.id = v_origen),
     new.usuario_id, (select u.nombre from public."Usuario" u where u.id = new.usuario_id),
     foto.estado_gestion, foto.estado_crm, foto.primer_wtsp_en, foto.proyecto_id, foto.etapa_tipologia_id);
  return null;
exception when others then
  if tg_op = 'INSERT' then
    raise warning 'LogAsignacionCliente: no se pudo anotar el cliente nuevo %: %', new.id, sqlerrm;
    return null;
  end if;
  raise;
end $$;

drop trigger if exists cliente_log_asignacion on public."Cliente";
create trigger cliente_log_asignacion after insert or update of usuario_id on public."Cliente"
  for each row execute function public.cliente_log_asignacion();

-- C. Comprobar (solo lectura): tabla y disparador deben existir, «cerrada» debe decir true y los registros parten en 0
select 'C1 tabla' as comprobacion, coalesce(to_regclass('public."LogAsignacionCliente"')::text, 'NO EXISTE') as resultado
union all
select 'C2 disparador', coalesce((select tgname::text from pg_trigger where tgname = 'cliente_log_asignacion' and not tgisinternal), 'NO EXISTE')
union all
select 'C3 cerrada al público', (select relrowsecurity::text from pg_class where oid = to_regclass('public."LogAsignacionCliente"'))
union all
select 'C4 registros', count(*)::text from public."LogAsignacionCliente";

-- Para mirar el registro cuando quieras:
--   select creado_en at time zone 'America/Santiago' as fecha, rut, estado, origen, destino, estado_gestion, estado_cliente
--   from public."LogAsignacionCliente" order by id desc limit 200;

-- D. Revertir (solo si hiciera falta; la última línea borra el registro)
--   drop trigger if exists cliente_log_asignacion on public."Cliente";
--   drop function if exists public.cliente_log_asignacion();
--   drop table if exists public."LogAsignacionCliente";
