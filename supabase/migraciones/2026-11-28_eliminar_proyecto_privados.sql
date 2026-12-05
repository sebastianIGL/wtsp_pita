-- Eliminar el proyecto «Privados» (Auténtica). NO se puede deshacer.
-- Si tiene algún cliente, prospecto, formulario, tipología o etapa, la base lo rechaza y no se borra nada.
do $$
declare
  pid uuid := 'd46331e0-cbdb-4419-a20b-2448070f6ebc';
begin
  if not exists (select 1 from public."Proyecto" where id = pid and nombre = 'Privados') then
    raise exception 'No se encontró el proyecto «Privados»: no se cambia nada';
  end if;
  if exists (select 1 from public."Cliente" where proyecto_id = pid)
     or exists (select 1 from public."Prospecto" where proyecto_id = pid)
     or exists (select 1 from public."Formulario" where proyecto_id = pid)
     or exists (select 1 from public."Tipologia" where proyecto_id = pid)
     or exists (select 1 from public."Etapa" where proyecto_id = pid) then
    raise exception 'El proyecto «Privados» ya tiene datos asociados: no se borra';
  end if;
  delete from public."ProyectoEjecutivo" where proyecto_id = pid;                       -- 1 ejecutivo bancario deja de tenerlo asignado
  update public."Usuario" set proyecto_ids = array_remove(proyecto_ids, pid) where pid = any(proyecto_ids);   -- 6 usuarios
  delete from public."Proyecto" where id = pid;
end $$;

select count(*) as quedan_privados from public."Proyecto" where id = 'd46331e0-cbdb-4419-a20b-2448070f6ebc';
