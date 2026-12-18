-- Recuperar archivos «sueltos» del bucket documentos-clientes: están guardados en Storage pero NO tienen registro en la tabla Documento, así que ningún usuario del CRM los ve.
-- Casi todos son subidas hechas desde el CRM por un ejecutivo cuyo registro no se creó (o versiones que un reemplazo dejó sin registro). Los de WhatsApp llevan otro nombre y también se recuperan.
--
-- Solo AGREGA filas a Documento (no borra ni modifica nada, ni toca el bucket). Se puede correr más de una vez: lo ya recuperado no se repite.
-- Cada documento recuperado queda marcado con  wa_media_id = 'recuperado-…'  (así se reconoce y se puede revertir).
-- Cómo queda cada uno: el tipo sale del nombre del archivo (si no calza con un tipo conocido, «Sin clasificar», que queda vigente para que el ejecutivo lo clasifique); de cada tipo, el archivo
-- MÁS NUEVO queda vigente solo si ese cliente no tiene ya un documento vigente de ese tipo; los demás quedan «quitados» (de respaldo: no se adjuntan a las evaluaciones ni cuentan como
-- entregados; administración los ve).
--
-- Se recuperan SOLO las conversaciones de la lista de abajo (la columna «carpeta» del resultado A). Quedaron fuera a propósito las que parecen pruebas del equipo (hay que quitar el «--» para incluirlas).
-- Si cambias la lista, cámbiala igual en los pasos B y C (es la misma en los tres).

-- A. Vista previa (solo lectura): qué se recuperaría, de quién y cómo quedaría. Revísala antes de correr B.
with lista(carpeta) as (values
  ('a764eeb7-6359-4884-90d1-7e7a4aeef6a4'),     -- Patricia Nicole (14 archivos, 26-nov)
  ('8907292c-bdde-4f3b-9746-09c3c37b1900'),     -- MADDY PAULINA CORTES ALVAREZ (5 archivos, 24-nov)
  ('f3255e3f-e3bf-4281-92e6-04a6166f745b'),     -- Marialejandra Astudillo (1 archivo, 24-sep)
  ('33654282-d347-4eb8-a7c4-59d8255f6bc5'),     -- Christian Negrillo (1 archivo, 22-sep)
  ('8c9feb3b-155c-476f-9d6f-184fa5f509aa'),     -- Camila Venegas (1 archivo, 10-sep)
  ('a2784a08-75d6-4bc2-b88a-ba3d484885e0')      -- manuel contreras (1 archivo, 19-ago)
  -- ,('22e5abec-4dce-4774-ac0c-55899e1353ee')  -- Mircio Pantoja (13 archivos, sep-oct): parecen pruebas del codeudor
  -- ,('d9ba1d66-6fbc-4f58-8b24-68964c1adbd6')  -- «test recordatorio» (6, agosto): pruebas
  -- ,('d4c7215e-0a50-4140-ad76-5bcb48251cb2')  -- «juan test» (5, agosto): pruebas
), reg as (
  select substring(url_storage from 'documentos-clientes/(.*)$') as ruta from public."Documento" where url_storage is not null
), sueltos as (
  select o.id::text as objeto, o.name, o.created_at, p.id as prospecto_id, p.nombre as cliente,
         substring(substring(o.name from position('/' in o.name) + 1) from '^(.+?)_[0-9]{13}_') as tipo_crudo,
         substring(o.name from position('/' in o.name) + 1) as resto
  from storage.objects o
  join lista l on l.carpeta = split_part(o.name, '/', 1)
  join public."Prospecto" p on p.id::text = l.carpeta
  where o.bucket_id = 'documentos-clientes' and o.name not like '%.emptyFolderPlaceholder' and o.name not in (select ruta from reg where ruta is not null)
), listos as (
  select s.*,
         case when s.tipo_crudo in ('liquidacion_sueldo','certificado_afp','carnet_identidad','antiguedad_laboral','libreta_ahorro','informe_deudas','otro','cedula_complementador','liquidaciones_complementador',
                                    'certificado_afp_complementador','antiguedad_laboral_complementador','informe_deudas_complementador','certificado_rsh','carpeta_tributaria_sii','declaracion_anual_impuestos','cartola_ahorro')
              then s.tipo_crudo else 'otro' end as tipo,
         case when s.tipo_crudo is not null then substring(s.resto from '^.+?_[0-9]{13}_(.*)$') else s.resto end as nombre_archivo
  from sueltos s
), ordenados as (
  select l.*, row_number() over (partition by l.prospecto_id, l.tipo order by l.created_at desc) as orden from listos l
)
select o.cliente, o.tipo, o.nombre_archivo, o.created_at::date as subido,
       case when o.tipo = 'otro' then 'VIGENTE (sin clasificar: lo clasifica el ejecutivo)'
            when o.orden = 1 and not exists (select 1 from public."Documento" d where d.prospecto_id = o.prospecto_id and d.tipo = o.tipo and d.descartado_en is null)
            then 'VIGENTE (el cliente no tiene otro de este tipo)' else 'de respaldo (quitado)' end as quedaria
from ordenados o
order by o.cliente, o.tipo, o.created_at desc;

-- B. Recuperar (agrega los registros). Misma lista que en A.
insert into public."Documento" (prospecto_id, tipo, nombre_archivo, url_storage, mime_type, verificado, creado_en, wa_media_id, descartado_en)
with lista(carpeta) as (values
  ('a764eeb7-6359-4884-90d1-7e7a4aeef6a4'),
  ('8907292c-bdde-4f3b-9746-09c3c37b1900'),
  ('f3255e3f-e3bf-4281-92e6-04a6166f745b'),
  ('33654282-d347-4eb8-a7c4-59d8255f6bc5'),
  ('8c9feb3b-155c-476f-9d6f-184fa5f509aa'),
  ('a2784a08-75d6-4bc2-b88a-ba3d484885e0')
), base as (
  select substring(url_storage from '^(.*documentos-clientes/)') as url from public."Documento" where url_storage like '%/documentos-clientes/%' limit 1
), reg as (
  select substring(url_storage from 'documentos-clientes/(.*)$') as ruta from public."Documento" where url_storage is not null
), sueltos as (
  select o.id::text as objeto, o.name, o.created_at, o.metadata, p.id as prospecto_id,
         substring(substring(o.name from position('/' in o.name) + 1) from '^(.+?)_[0-9]{13}_') as tipo_crudo,
         substring(o.name from position('/' in o.name) + 1) as resto
  from storage.objects o
  join lista l on l.carpeta = split_part(o.name, '/', 1)
  join public."Prospecto" p on p.id::text = l.carpeta
  where o.bucket_id = 'documentos-clientes' and o.name not like '%.emptyFolderPlaceholder' and o.name not in (select ruta from reg where ruta is not null)
), listos as (
  select s.*,
         case when s.tipo_crudo in ('liquidacion_sueldo','certificado_afp','carnet_identidad','antiguedad_laboral','libreta_ahorro','informe_deudas','otro','cedula_complementador','liquidaciones_complementador',
                                    'certificado_afp_complementador','antiguedad_laboral_complementador','informe_deudas_complementador','certificado_rsh','carpeta_tributaria_sii','declaracion_anual_impuestos','cartola_ahorro')
              then s.tipo_crudo else 'otro' end as tipo,
         case when s.tipo_crudo is not null then substring(s.resto from '^.+?_[0-9]{13}_(.*)$') else s.resto end as nombre_archivo
  from sueltos s
), ordenados as (
  select l.*, row_number() over (partition by l.prospecto_id, l.tipo order by l.created_at desc) as orden from listos l
)
select o.prospecto_id, o.tipo, o.nombre_archivo, (select url from base) || o.name, o.metadata->>'mimetype', false, o.created_at, 'recuperado-' || o.objeto,
       case when o.tipo = 'otro' or (o.orden = 1 and not exists (select 1 from public."Documento" d where d.prospecto_id = o.prospecto_id and d.tipo = o.tipo and d.descartado_en is null)) then null else now() end
from ordenados o
where (select url from base) is not null;

-- C. Comprobar (solo lectura): cuántos se recuperaron (vigentes / de respaldo) y cuántos archivos sueltos quedan en total (deben quedar solo los de la lista que dejaste fuera y los placeholders)
with reg as (
  select substring(url_storage from 'documentos-clientes/(.*)$') as ruta from public."Documento" where url_storage is not null
)
select 'C1 recuperados (vigentes / de respaldo)' as comprobacion,
       (count(*) filter (where descartado_en is null))::text || ' / ' || (count(*) filter (where descartado_en is not null))::text as resultado
from public."Documento" where wa_media_id like 'recuperado-%'
union all
select 'C2 archivos sueltos que quedan', count(*)::text
from storage.objects o
where o.bucket_id = 'documentos-clientes' and o.name not like '%.emptyFolderPlaceholder' and o.name not in (select ruta from reg where ruta is not null);

-- D. Revertir (solo si hiciera falta; quita los registros recuperados, los archivos del bucket no se tocan)
--   delete from public."Documento" where wa_media_id like 'recuperado-%';
