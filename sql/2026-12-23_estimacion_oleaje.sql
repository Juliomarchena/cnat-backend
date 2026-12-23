-- CNAT · estimación de oleaje a 5 días · acompaña al backend v2.7.0. Solo crea una tabla; no toca nada existente.
begin;
create table if not exists public.wave_estimates (
  corrida   timestamptz not null,                -- pronóstico de la NOAA que se usó
  desde     date        not null,                -- primer día (Lima); 6 días con 4 tramos de 6 horas
  modelo    text        not null,
  zonas     jsonb       not null,                -- {"norte":[24 niveles 0-3], "centro":[…], "sur":[…]}
  calculado timestamptz not null default now(),
  primary key (corrida, desde, modelo)
);
alter table public.wave_estimates enable row level security;       -- sin políticas: solo entra el servidor
revoke all on public.wave_estimates from anon, authenticated;
commit;
