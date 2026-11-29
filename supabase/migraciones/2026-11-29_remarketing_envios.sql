-- Cuántos mensajes de remarketing se le han enviado a cada cliente (máximo 2). Solo agrega una columna.
alter table public."Cliente" add column if not exists remarketing_envios integer not null default 0;

select count(*) as columna_creada
  from information_schema.columns where table_schema = 'public' and table_name = 'Cliente' and column_name = 'remarketing_envios';   -- debe decir 1
