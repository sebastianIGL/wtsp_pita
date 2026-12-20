-- «Encuentra tu proyecto» (app/services/recomendador.py): guarda cada consulta del recomendador SIN datos personales, para poder entrenar un modelo más adelante.
--   · RecomendacionSolicitud: las respuestas en BANDAS (sueldo por tramos de $100.000, ahorro por tramos de 10 UF…), la región y comunas elegidas, y lo que se recomendó (proyecto, tipología, puntaje).
--     Nada de nombre, correo, teléfono, RUT ni dirección de internet.
--   · RecomendacionInteres: qué proyecto abrió la persona desde su recomendación.
-- Con RLS y sin políticas: solo el servidor (con su llave de servicio) escribe y lee; el público no puede tocar estas tablas. Se puede correr más de una vez.
-- Si estas tablas no existen, el recomendador funciona igual: solo que no guarda nada.

-- A. Crear
create table if not exists public."RecomendacionSolicitud" (
  id         uuid primary key,
  creado_en  timestamptz not null default now(),
  version    text not null,                       -- qué versión del modelo respondió (para comparar después)
  uf         numeric,                             -- la UF que se usó
  entradas   jsonb not null check (jsonb_typeof(entradas) = 'object'),
  resultados jsonb not null check (jsonb_typeof(resultados) = 'object')
);

create table if not exists public."RecomendacionInteres" (
  id           bigint generated always as identity primary key,
  solicitud_id uuid not null references public."RecomendacionSolicitud"(id) on delete cascade,
  slug         text not null check (char_length(slug) between 1 and 120),
  creado_en    timestamptz not null default now()
);

create index if not exists recomendacion_solicitud_creado_en_idx on public."RecomendacionSolicitud" (creado_en);
create index if not exists recomendacion_interes_solicitud_idx on public."RecomendacionInteres" (solicitud_id);

alter table public."RecomendacionSolicitud" enable row level security;
alter table public."RecomendacionInteres" enable row level security;

-- B. Comprobar (deben salir 2 filas, ambas con rls = true)
select c.relname as tabla, c.relrowsecurity as rls from pg_class c join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'public' and c.relname in ('RecomendacionSolicitud', 'RecomendacionInteres') order by 1;

-- C. Revertir (solo si hiciera falta; borra lo guardado)
-- drop table if exists public."RecomendacionInteres";
-- drop table if exists public."RecomendacionSolicitud";
