-- Guarda CUÁNDO el cliente pidió hablar con un ejecutivo (hoy solo se guarda que lo pidió). Sirve para la sección «Clientes interesados» del panel de administración:
-- medir cuánto tarda la atención y marcar en amarillo/rojo a quien lleva 24/48 horas esperando.
-- Solo AGREGA una columna a Prospecto (nadie queda afectado: parte vacía). Se puede correr más de una vez.

-- A. La columna
alter table public."Prospecto" add column if not exists pidio_ejecutivo_en timestamptz;

-- B. A quienes ya lo habían pedido se les pone una fecha APROXIMADA (la de su último mensaje; si no hay, la última actualización de la conversación). Desde ahora se guarda la exacta.
update public."Prospecto"
set pidio_ejecutivo_en = coalesce(ultimo_entrante_en, actualizado_en)
where quiere_contacto_ejecutivo is true and pidio_ejecutivo_en is null;

-- C. Comprobar (solo lectura): cuántos pidieron ejecutivo y cuántos ya tienen fecha (deben ser iguales)
select 'C1 pidieron ejecutivo' as comprobacion, count(*)::text as resultado from public."Prospecto" where quiere_contacto_ejecutivo is true
union all
select 'C2 con fecha', count(*)::text from public."Prospecto" where quiere_contacto_ejecutivo is true and pidio_ejecutivo_en is not null;

-- D. Revertir (solo si hiciera falta)
--   alter table public."Prospecto" drop column if exists pidio_ejecutivo_en;
