-- Valor de la bodega de cada proyecto (en UF), para ofrecerla en la cotización como el estacionamiento. Vacío = el proyecto no ofrece bodega.
-- Solo AGREGA una columna: no cambia ningún dato. Se puede correr más de una vez.

alter table public."Proyecto" add column if not exists valor_bodega_uf numeric check (valor_bodega_uf is null or valor_bodega_uf > 0);

-- Comprobar (solo lectura): debe decir que la columna existe y cuántos proyectos ya tienen bodega (al principio, 0)
select 'C1 columna' as comprobacion, coalesce((select column_name::text from information_schema.columns where table_schema = 'public' and table_name = 'Proyecto' and column_name = 'valor_bodega_uf'), 'NO EXISTE') as resultado
union all
select 'C2 proyectos con bodega', count(*)::text from public."Proyecto" where valor_bodega_uf is not null;

-- Revertir (solo si hiciera falta)
--   alter table public."Proyecto" drop column if exists valor_bodega_uf;
