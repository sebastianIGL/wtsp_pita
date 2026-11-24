-- Ticketera: reportes de errores y mejoras de la plataforma, con base propia. Los ve y responde el owner desde el panel de administracion; nadie recibe correos.
-- Es seguro correrlo mas de una vez. Mientras no se corra, la pantalla de tickets avisa que aun no esta activada.

-- A. Los tickets
create table if not exists public."Ticket" (
  id                  bigint generated always as identity primary key,
  usuario_id          uuid references public."Usuario"(id) on delete set null,
  usuario_nombre      text,                                                                  -- su nombre al levantarlo (se sigue viendo aunque cambie)
  usuario_rol         text,
  inmobiliaria        text not null check (char_length(inmobiliaria) between 1 and 255),
  correo              text not null check (char_length(correo) between 3 and 200),
  descripcion         text not null check (char_length(descripcion) between 10 and 2000),
  cliente_ref         text check (cliente_ref is null or char_length(cliente_ref) between 1 and 60),   -- ID de cliente, si el ticket es por uno en especifico
  adjuntos            jsonb not null default '[]',                                           -- pantallazos: [{ruta, nombre, mime, bytes}] en el bucket privado tickets-adjuntos
  estado              text not null default 'pendiente' check (estado in ('pendiente', 'en_revision', 'resuelto')),
  respuesta           text check (respuesta is null or char_length(respuesta) between 1 and 2000),
  resuelto_en         timestamptz,
  resuelto_por        uuid references public."Usuario"(id) on delete set null,
  resuelto_por_nombre text,
  creado_en           timestamptz not null default now(),
  actualizado_en      timestamptz not null default now()
);
create index if not exists ticket_por_estado on public."Ticket" (estado, creado_en desc);
create index if not exists ticket_por_usuario on public."Ticket" (usuario_id, creado_en desc);

-- B. Cerrada al publico: solo el servidor (clave de servicio) puede leerla o escribirla.
alter table public."Ticket" enable row level security;

-- C. Bucket PRIVADO para los pantallazos (sin politicas: solo el servidor accede, con la clave de servicio)
insert into storage.buckets (id, name, public) values ('tickets-adjuntos', 'tickets-adjuntos', false) on conflict (id) do nothing;

-- D. Comprobar (solo lectura): tabla existe y vacia, seguridad por filas activa, bucket privado
select 'D1 tabla Ticket' as comprobacion, coalesce((select 'existe, ' || (select count(*) from public."Ticket")::text || ' tickets'), 'NO EXISTE') as resultado
union all
select 'D2 seguridad por filas', coalesce((select relrowsecurity::text from pg_class where oid = to_regclass('public."Ticket"')), 'NO EXISTE')
union all
select 'D3 bucket privado', coalesce((select 'existe, publico = ' || public::text from storage.buckets where id = 'tickets-adjuntos'), 'NO EXISTE');

-- E. Revertir (solo si hiciera falta; borra los tickets)
--   drop table if exists public."Ticket";
--   delete from storage.objects where bucket_id = 'tickets-adjuntos';
--   delete from storage.buckets where id = 'tickets-adjuntos';
