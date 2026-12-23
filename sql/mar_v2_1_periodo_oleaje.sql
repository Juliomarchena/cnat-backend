-- mar_v2_1_periodo_oleaje · PENDIENTE de aplicar · MICROHELP © 2026
-- Período del pico (s) por tramo de 6 horas: mediana de los puertos de la zona. Solo agrega una columna vacía.
alter table public.wave_model_zone_day add column if not exists periodos numeric[];
