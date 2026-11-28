-- Seminuevos (etapa 2B): dos columnas para guardar lo que ya trae Buydepa y hoy se pierde.
--   datos_externos: lo que puede mostrarse en el sitio (comuna, arrendado o vacio, estudio, coordenadas, esquema del pie).
--   datos_internos: SOLO uso interno, nunca sale a una ruta publica ni a la pantalla (identificador en Buydepa, inmobiliaria duena del stock, propio o de terceros, tags comerciales).
-- Solo AGREGA dos columnas a Proyecto (vacias): ningun proyecto cambia. La ejecuta el dueno en el SQL Editor de Supabase, completa y de una vez. Es seguro correrla mas de una vez.
-- Hay que correrla ANTES de que se suba el codigo nuevo: la sincronizacion escribe en estas columnas.

-- A. Crear las columnas
alter table public."Proyecto" add column if not exists datos_externos jsonb not null default '{}'::jsonb;
alter table public."Proyecto" add column if not exists datos_internos jsonb not null default '{}'::jsonb;

-- B. Comprobar (solo lectura): 4 filas
select 'C1 columnas nuevas' as comprobacion, coalesce(string_agg(column_name::text, ', ' order by column_name), 'NO EXISTEN') as resultado
from information_schema.columns where table_schema = 'public' and table_name = 'Proyecto' and column_name in ('datos_externos', 'datos_internos')
union all
select 'C2 proyectos (total / con las dos columnas vacias)', count(*)::text || ' / ' || count(*) filter (where datos_externos = '{}'::jsonb and datos_internos = '{}'::jsonb)::text
from public."Proyecto"
union all
select 'C3 seguridad por filas en Proyecto', coalesce((select relrowsecurity::text from pg_class where oid = to_regclass('public."Proyecto"')), 'NO EXISTE')
union all
select 'C4 politicas sobre Proyecto (quien puede leerlo con su sesion)', coalesce(string_agg(policyname || ' [' || cmd || ' para ' || array_to_string(roles, ',') || ']', '; '), 'ninguna')
from pg_policies where schemaname = 'public' and tablename = 'Proyecto';

-- C. Revertir (solo si hiciera falta; borra lo guardado en esas dos columnas)
--   alter table public."Proyecto" drop column if exists datos_internos;
--   alter table public."Proyecto" drop column if exists datos_externos;
