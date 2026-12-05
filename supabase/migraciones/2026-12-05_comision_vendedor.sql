-- Comisión del vendedor por proyecto (porcentaje del valor de la vivienda o monto fijo en UF). La escriben owner y administradores desde Herramientas → «Comisiones de vendedores».
-- Solo crea una tabla nueva: no modifica nada de lo que existe. Se puede correr más de una vez.

create table if not exists public."ComisionVendedor" (
  proyecto_id      uuid primary key references public."Proyecto"(id) on delete cascade,
  tipo             text not null check (tipo in ('pct', 'uf')),
  valor            numeric not null check (valor > 0),
  actualizado_en   timestamptz not null default now(),
  actualizado_por  text,
  check (tipo <> 'pct' or valor <= 100)
);

-- Cerrada al público: solo el servidor (clave de servicio) puede leerla o escribirla.
alter table public."ComisionVendedor" enable row level security;
revoke all on public."ComisionVendedor" from anon, authenticated;

-- Comprobar (solo lectura): la tabla debe existir, «cerrada» debe decir true y parte con 0 proyectos
select 'C1 tabla' as comprobacion, coalesce(to_regclass('public."ComisionVendedor"')::text, 'NO EXISTE') as resultado
union all
select 'C2 cerrada al público', (select relrowsecurity::text from pg_class where oid = to_regclass('public."ComisionVendedor"'))
union all
select 'C3 proyectos con comisión', count(*)::text from public."ComisionVendedor";

-- Revertir (solo si hiciera falta; borra las comisiones escritas)
--   drop table if exists public."ComisionVendedor";
