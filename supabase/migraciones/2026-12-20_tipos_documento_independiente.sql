-- Nuevos tipos de documento para que la evaluación y el bot pidan lo mismo que «Cotizar» (trabajador independiente).
-- Solo AMPLÍA los tipos permitidos: no toca ningún documento guardado. Se puede correr más de una vez.

-- A. Ampliar
alter table public."Documento" drop constraint if exists documentos_tipo_check;
alter table public."Documento" drop constraint if exists "Documento_tipo_check";
alter table public."Documento" add constraint documentos_tipo_check check (tipo in (
  'liquidacion_sueldo', 'certificado_afp', 'carnet_identidad', 'antiguedad_laboral', 'libreta_ahorro', 'informe_deudas', 'otro',
  'cedula_complementador', 'liquidaciones_complementador', 'certificado_afp_complementador', 'antiguedad_laboral_complementador', 'informe_deudas_complementador',
  'certificado_rsh', 'carpeta_tributaria_sii', 'declaracion_anual_impuestos', 'cartola_ahorro',
  'carpeta_tributaria_personal', 'formulario_29', 'pago_f29', 'inicio_actividades', 'aceptacion_declaraciones'));

-- B. Comprobar (debe salir documentos_tipo_check)
select conname from pg_constraint where conrelid = 'public."Documento"'::regclass and contype = 'c';

-- C. Revertir (solo si hiciera falta y no hay documentos con los tipos nuevos): repetir A sin la última línea de tipos.
