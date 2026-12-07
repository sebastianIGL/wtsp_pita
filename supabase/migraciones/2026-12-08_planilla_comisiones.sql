-- Planilla «Estimador de Comisión Broker» (valores BRUTOS): deja los planes de comisión como la planilla del dueño.
-- Cada fila de la planilla tiene: Ticket (UF), % (lo que paga la inmobiliaria sobre el ticket = «Comisión nuestra»), % Comisión Broker (la parte de esa comisión que gana quien vende), la condición de pago y el bono.
--   comisión por venta ($) = ticket × % × % Comisión Broker × valor UF          (por eso la columna «porcentaje» queda en ticket × el efectivo: % × % Comisión Broker ÷ 100)
--   bono = uno por cada 3 ventas completas del plan (monto en «bono_3_clp»)
-- Se puede correr más de una vez. Los bonos que ya estaban se conservan (las filas nuevas parten sin bono: se cargan después con un update). No toca ningún cliente.

-- A. Columnas nuevas (la % de la planilla y la % que se lleva el broker; «porcentaje» sigue siendo el efectivo, así la calculadora de Herramientas no cambia)
alter table public."PlanComision" add column if not exists porcentaje_comision numeric check (porcentaje_comision is null or (porcentaje_comision > 0 and porcentaje_comision <= 100));
alter table public."PlanComision" add column if not exists porcentaje_broker   numeric check (porcentaje_broker   is null or (porcentaje_broker   > 0 and porcentaje_broker   <= 100));

-- B. Las 9 filas de la planilla
insert into public."PlanComision" (clave, nombre, ticket_uf, porcentaje, porcentaje_comision, porcentaje_broker, condicion, orden, activo) values
  ('vinedos_ds19',      'Viñedos de Rengo DS19',        2400, 0.243, 0.90, 27, 'Comisión única contra promesa',              1, true),
  ('vinedos_ds1',       'Viñedos de rengo Ds1-2/3',     1600, 0.300, 1.00, 30, 'Comisión única contra promesa',              2, true),
  ('seminuevos',        'Seminuevos',                   2100, 1.000, 4.00, 25, '50% a la promesa, 50% a la escritura',       3, true),
  ('vertice_1',         'Vertice I',                    2500, 0.240, 0.80, 30, 'Comisión única contra promesa',              4, true),
  ('vertice_2',         'Vertice II',                   2500, 0.400, 0.80, 50, 'Comisión única contra promesa',              5, true),
  ('alto_piramide_1',   'Alto piramide 1',              2600, 0.300, 0.60, 50, 'Comisión única contra promesa',              6, true),
  ('alto_piramide_2',   'Alto piramide 2',              2800, 0.300, 0.60, 50, 'Comisión única contra promesa',              7, true),
  ('alturas_costa_mar', 'Alturas de costa mar',         2800, 0.240, 0.80, 30, 'Comisión única contra promesa',              8, true),
  ('jardines_volcanes', 'Jardines de los volcanes',     2600, 0.450, 1.50, 30, 'Comisión única contra promesa',              9, true)
on conflict (clave) do update set nombre = excluded.nombre, ticket_uf = excluded.ticket_uf, porcentaje = excluded.porcentaje, porcentaje_comision = excluded.porcentaje_comision,
  porcentaje_broker = excluded.porcentaje_broker, condicion = excluded.condicion, orden = excluded.orden, activo = true;

-- C. Los dos planes generales de antes ya no están en la planilla: se desactivan (no se borran; para volver a verlos: update ... set activo = true)
update public."PlanComision" set activo = false where clave in ('subsidios_futura', 'subsidios_inmediata');

-- D. A qué proyecto se aplica cada fila (los que existen con ese nombre; se puede repetir). «Jardines de los volcanes» no tiene aún un proyecto con ese nombre: se asigna cuando exista.
insert into public."PlanComisionAsignacion" (plan_clave, proyecto_id)
select v.plan, p.id::text from public."Proyecto" p cross join (values ('alto_piramide_1'), ('alto_piramide_2')) as v(plan) where p.nombre = 'Alto Piramide'
on conflict do nothing;
insert into public."PlanComisionAsignacion" (plan_clave, proyecto_id)
select v.plan, p.id::text from public."Proyecto" p cross join (values ('vertice_1'), ('vertice_2')) as v(plan) where p.nombre = 'Condominio Vértice Etapa'
on conflict do nothing;
insert into public."PlanComisionAsignacion" (plan_clave, proyecto_id)
select 'alturas_costa_mar', p.id::text from public."Proyecto" p where p.nombre = 'Imagen Alturas de Costamar'
on conflict do nothing;

-- E. Comprobar (solo lectura): 9 planes activos y sus asignaciones por plan
select 'E1 planes activos' as comprobacion, count(*)::text as resultado from public."PlanComision" where activo
union all
select 'E2 ' || c.clave, c.nombre || ' · ticket ' || c.ticket_uf || ' · ' || c.porcentaje_comision || ' % × ' || c.porcentaje_broker || ' % broker = ' || round(c.ticket_uf * c.porcentaje_comision / 100 * c.porcentaje_broker / 100, 2) || ' UF por venta · proyectos asignados: '
       || (select count(*) from public."PlanComisionAsignacion" a where a.plan_clave = c.clave)
from public."PlanComision" c where c.activo order by 1;

-- F. Revertir (solo si hiciera falta; no devuelve los montos anteriores)
--   alter table public."PlanComision" drop column if exists porcentaje_comision, drop column if exists porcentaje_broker;
--   update public."PlanComision" set activo = true where clave in ('subsidios_futura', 'subsidios_inmediata');
