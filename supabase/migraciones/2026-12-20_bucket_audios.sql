-- Espacio privado para guardar los audios que mandan los clientes por WhatsApp (app/services/audios.py).
-- Privado: solo se escuchan desde el CRM, con sesión y con permiso sobre el cliente. Se puede correr más de una vez.

-- A. Crear
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('audios-clientes', 'audios-clientes', false, 16777216, array['audio/ogg', 'audio/mpeg', 'audio/mp4', 'audio/aac', 'audio/amr'])
on conflict (id) do nothing;

-- B. Comprobar (debe salir una fila, con public = false)
select id, public, file_size_limit, allowed_mime_types from storage.buckets where id = 'audios-clientes';

-- C. Revertir (solo si hiciera falta): en Supabase → Storage → audios-clientes → «Delete bucket».
