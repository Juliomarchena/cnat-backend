-- CNAT · pronóstico de oleaje calibrado con satélites · acompaña al backend v2.7.0. Solo crea dos tablas; no toca nada existente.
create table if not exists public.wave_estimates (
  corrida   timestamptz not null,                -- pronóstico de la NOAA que se usó
  desde     date        not null,                -- primer día (Lima); 6 días con 4 tramos de 6 horas
  modelo    text        not null,
  zonas     jsonb       not null,                -- {"norte":[[metros, veces lo normal, nivel, nivel por momentos] × 24], …}
  calculado timestamptz not null default now(),
  primary key (corrida, desde, modelo)
);
create table if not exists public.wave_models (
  version text        primary key,               -- fecha del reentrenamiento
  modelo  jsonb       not null,
  medidas jsonb       not null default '{}',     -- acierto frente a las olas medidas
  activo  boolean     not null default false,
  creado  timestamptz not null default now()
);
-- Sin políticas: solo entra el servidor con su clave de servicio
alter table public.wave_estimates enable row level security;
alter table public.wave_models    enable row level security;
revoke all on public.wave_estimates, public.wave_models from anon, authenticated;
