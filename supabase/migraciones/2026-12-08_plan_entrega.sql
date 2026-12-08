-- Filas de la planilla que se distinguen por la ENTREGA (Vértice I = entrega inmediata, Vértice II = entrega 2027) y la asignación de «Alturas de Costamar».
-- Sirve para que el sistema elija solo la fila correcta según la etapa del cliente (Etapa 1 = entrega inmediata, Etapa 2 = entrega futura), sin adivinar por el precio.
-- Se puede correr más de una vez. No toca ningún cliente ni borra nada. El sistema funciona igual si todavía no se corre (solo que Vértice quedaría «por confirmar» al tener dos filas).

-- A. Columna nueva: 'inmediata' | 'futura' (vacía = la fila vale para cualquier entrega)
alter table public."PlanComision" add column if not exists entrega text check (entrega is null or entrega in ('inmediata', 'futura'));

-- B. Vértice I es entrega inmediata y Vértice II es entrega futura (fines de 2027)
update public."PlanComision" set entrega = 'inmediata' where clave = 'vertice_1';
update public."PlanComision" set entrega = 'futura'    where clave = 'vertice_2';

-- C. «Alturas de Costamar» (hoy el proyecto se llama así, sin «Imagen»): se le asigna su fila de la planilla
insert into public."PlanComisionAsignacion" (plan_clave, proyecto_id)
select 'alturas_costa_mar', p.id::text from public."Proyecto" p where p.nombre ilike '%Alturas de Costamar%'
on conflict do nothing;

-- D. Comprobar (solo lectura): Vértice I = inmediata, Vértice II = futura, y Alturas de Costa Mar con 1 proyecto asignado
select 'D1 ' || c.clave as comprobacion, coalesce(c.entrega, 'cualquiera') || ' · proyectos asignados: ' || (select count(*) from public."PlanComisionAsignacion" a where a.plan_clave = c.clave) as resultado
from public."PlanComision" c where c.clave in ('vertice_1', 'vertice_2', 'alturas_costa_mar') order by 1;

-- E. Revertir (solo si hiciera falta)
--   alter table public."PlanComision" drop column if exists entrega;
--   delete from public."PlanComisionAsignacion" where plan_clave = 'alturas_costa_mar';
