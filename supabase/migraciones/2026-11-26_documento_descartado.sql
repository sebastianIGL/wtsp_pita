-- Documentos «quitados» (no borrados): un ejecutivo puede dejar vacio el espacio de un documento para subir uno nuevo, y el anterior queda de RESPALDO (el archivo y su registro no se tocan).
-- Solo AGREGA dos columnas a Documento: ningun documento existente cambia (todos quedan «activos»). Es seguro correrlo mas de una vez.
-- Mientras no se corra, todo funciona como siempre y «Quitar» avisa que aun no esta activado.

-- A. Quien y cuando lo quito (nulo = documento activo)
alter table public."Documento" add column if not exists descartado_en  timestamptz;
alter table public."Documento" add column if not exists descartado_por uuid references public."Usuario"(id) on delete set null;

-- B. Los documentos activos de cada cliente se consultan siempre: indice parcial
create index if not exists documento_activos on public."Documento" (prospecto_id, tipo) where descartado_en is null;

-- C. Comprobar (solo lectura): deben aparecer las dos columnas y todos los documentos activos (descartados = 0)
select 'C1 columnas nuevas' as comprobacion, string_agg(column_name::text, ', ' order by column_name) as resultado
from information_schema.columns where table_schema = 'public' and table_name = 'Documento' and column_name in ('descartado_en', 'descartado_por')
union all
select 'C2 documentos activos / descartados', count(*) filter (where descartado_en is null)::text || ' / ' || count(*) filter (where descartado_en is not null)::text from public."Documento";

-- D. Revertir (solo si hiciera falta; los documentos quitados volverian a verse como activos)
--   drop index if exists public.documento_activos;
--   alter table public."Documento" drop column if exists descartado_por;
--   alter table public."Documento" drop column if exists descartado_en;
