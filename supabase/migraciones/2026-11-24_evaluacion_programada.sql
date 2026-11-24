-- Evaluacion programada: dejar lista la evaluacion y que el correo a los ejecutivos bancarios salga en horario laboral (lunes a viernes, 9:00 a 19:00, hora de Chile) o a la fecha y hora elegidas.
-- Es seguro correrlo mas de una vez. Mientras no se corra, «Enviar ahora» funciona como siempre y las opciones de programar avisan que aun no estan activadas.

create table if not exists public."EvaluacionProgramada" (
  id          bigint generated always as identity primary key,
  cliente_id  bigint not null references public."Cliente"(id) on delete cascade,
  usuario_id  uuid references public."Usuario"(id) on delete set null,                      -- quien la dejo programada: el correo sale a su nombre
  enviar_en   timestamptz not null,
  ejecutivos  text[] not null default '{}',                                                   -- correos de los ejecutivos bancarios elegidos (vacio = todos los disponibles)
  nota        text check (nota is null or char_length(nota) <= 500),
  estado      text not null default 'pendiente' check (estado in ('pendiente', 'enviando', 'enviada', 'error', 'cancelada', 'vencida')),
  detalle     text check (detalle is null or char_length(detalle) <= 500),                    -- a quienes se envio, o por que fallo
  enviada_en  timestamptz,
  creado_en   timestamptz not null default now()
);

-- El ciclo de cada minuto solo mira las pendientes; la pantalla busca por cliente.
create index if not exists evaluacion_programada_pendientes on public."EvaluacionProgramada" (enviar_en) where estado = 'pendiente';
create index if not exists evaluacion_programada_por_cliente on public."EvaluacionProgramada" (cliente_id, creado_en desc);

-- Cerrada al publico: solo el servidor (clave de servicio) puede leerla o escribirla.
alter table public."EvaluacionProgramada" enable row level security;

-- Comprobar (solo lectura): tabla existe y seguridad por filas activa
select 'tabla EvaluacionProgramada' as comprobacion, coalesce((select 'existe' from pg_class where oid = to_regclass('public."EvaluacionProgramada"')), 'NO EXISTE') as resultado
union all
select 'seguridad por filas', coalesce((select relrowsecurity::text from pg_class where oid = to_regclass('public."EvaluacionProgramada"')), 'NO EXISTE');

-- Revertir (solo si hiciera falta)
--   drop table if exists public."EvaluacionProgramada";
