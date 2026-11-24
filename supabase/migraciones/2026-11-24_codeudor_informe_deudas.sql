-- Codeudor: nuevo tipo de documento «Informe de deudas CMF del codeudor» (informe_deudas_complementador).
-- La tabla Documento solo acepta los tipos de una lista (restriccion CHECK): hay que agregar el nuevo. Es seguro correrlo mas de una vez y no cambia ningun documento existente.
-- Mientras no se corra, subir ese documento da error; todo lo demas del codeudor funciona.

-- A. Reemplazar la restriccion de tipos (se busca la que ya existe sobre la columna «tipo», sea cual sea su nombre)
do $$
declare c record;
begin
  for c in
    select conname from pg_constraint
    where conrelid = 'public."Documento"'::regclass and contype = 'c' and pg_get_constraintdef(oid) like 'CHECK ((tipo = ANY%'
  loop
    execute format('alter table public."Documento" drop constraint %I', c.conname);
  end loop;
  alter table public."Documento" drop constraint if exists documento_tipo_check;
  alter table public."Documento" add constraint documento_tipo_check check (tipo in (
    'liquidacion_sueldo', 'certificado_afp', 'carnet_identidad', 'antiguedad_laboral', 'libreta_ahorro', 'informe_deudas', 'otro',
    'cedula_complementador', 'liquidaciones_complementador', 'certificado_afp_complementador', 'antiguedad_laboral_complementador', 'informe_deudas_complementador',
    'certificado_rsh', 'carpeta_tributaria_sii', 'declaracion_anual_impuestos', 'cartola_ahorro'));
end $$;

-- B. Comprobar (solo lectura): debe decir que existe una sola restriccion y que incluye el tipo nuevo
select 'B1 restricciones sobre tipo' as comprobacion, count(*)::text as resultado
from pg_constraint where conrelid = 'public."Documento"'::regclass and contype = 'c' and pg_get_constraintdef(oid) like 'CHECK ((tipo = ANY%'
union all
select 'B2 incluye informe_deudas_complementador', (pg_get_constraintdef(oid) like '%informe_deudas_complementador%')::text
from pg_constraint where conrelid = 'public."Documento"'::regclass and conname = 'documento_tipo_check';

-- C. Revertir (solo si hiciera falta; antes hay que borrar o reclasificar los documentos de ese tipo)
--   alter table public."Documento" drop constraint if exists documento_tipo_check;
--   alter table public."Documento" add constraint documento_tipo_check check (tipo in (
--     'liquidacion_sueldo', 'certificado_afp', 'carnet_identidad', 'antiguedad_laboral', 'libreta_ahorro', 'informe_deudas', 'otro',
--     'cedula_complementador', 'liquidaciones_complementador', 'certificado_afp_complementador', 'antiguedad_laboral_complementador',
--     'certificado_rsh', 'carpeta_tributaria_sii', 'declaracion_anual_impuestos', 'cartola_ahorro'));
