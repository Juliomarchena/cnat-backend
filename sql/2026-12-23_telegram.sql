-- CNAT · avisos por Telegram · 23/12/2026 · acompaña al backend v2.6.1
-- Ejecutar ANTES de poner TELEGRAM_BOT_TOKEN en Render. Solo crea dos tablas; no toca nada existente.
begin;

create table if not exists public.telegram_suscriptores (
  chat_id          bigint primary key,
  nombre           text,
  activo           boolean     not null default true,
  silenciado_hasta timestamptz,
  creado           timestamptz not null default now()
);

create table if not exists public.telegram_avisos (
  clave      text primary key,                      -- un evento, un aviso
  tipo       text        not null,
  texto      text        not null,
  datos      jsonb       not null default '{}',
  pendientes jsonb       not null default '[]',     -- celulares a los que falta entregar
  creado     timestamptz not null default now()
);
create index if not exists telegram_avisos_creado on public.telegram_avisos (creado desc);

-- Sin políticas: solo entra el servidor con su clave de servicio
alter table public.telegram_suscriptores enable row level security;
alter table public.telegram_avisos       enable row level security;
revoke all on public.telegram_suscriptores, public.telegram_avisos from anon, authenticated;

commit;
