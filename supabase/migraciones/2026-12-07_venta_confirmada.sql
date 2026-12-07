-- Confirmación de ventas: una venta en «Compra» cuenta para las comisiones solo cuando owner o un administrador la confirma (pestaña «Comisiones» del panel de administración).
-- Al confirmar se puede anotar el precio final de venta (por ejemplo, con un descuento de oferta). Solo crea una tabla nueva. Se puede correr más de una vez.

create table if not exists public."VentaConfirmada" (
  cliente_id       bigint primary key references public."Cliente"(id) on delete cascade,
  confirmada_en    timestamptz not null default now(),
  confirmada_por   text,
  precio_uf        numeric check (precio_uf is null or precio_uf > 0)
);

-- Cerrada al público: solo el servidor (clave de servicio) puede leerla o escribirla.
alter table public."VentaConfirmada" enable row level security;
revoke all on public."VentaConfirmada" from anon, authenticated;

-- Comprobar (solo lectura): la tabla debe existir, «cerrada» debe decir true y parte con 0 ventas confirmadas
select 'C1 tabla' as comprobacion, coalesce(to_regclass('public."VentaConfirmada"')::text, 'NO EXISTE') as resultado
union all
select 'C2 cerrada al público', (select relrowsecurity::text from pg_class where oid = to_regclass('public."VentaConfirmada"'))
union all
select 'C3 ventas confirmadas', count(*)::text from public."VentaConfirmada";

-- Revertir (solo si hiciera falta; borra las confirmaciones)
--   drop table if exists public."VentaConfirmada";
