-- CNAT · ¿podría salirse el mar? · acompaña al backend v2.9.0. Va antes que el código. No borra ni cambia datos.
alter table public.wave_estimates add column if not exists desborde jsonb;
-- Nivel de cada hora de los últimos 3 días (mediana, metros) → [[puerto, hora, metros]]
create or replace function public.nivel_3_dias() returns jsonb
language sql stable set search_path = '' as $$
  with q as (
    select h.station_code c, h.hour_start t, round((percentile_cont(0.5) within group (order by x.v))::numeric, 3) m
    from public.sea_level_hourly h, unnest(h.values_m) as x(v)
    where h.hour_start >= now() - interval '73 hours' and h.sensor = 'rad' and x.v is not null
      and h.station_code in ('call','chan','chimb','lobos','mata','paita','pisco','salav','sjuan')
    group by 1, 2 having count(*) >= 30)
  select coalesce(jsonb_agg(jsonb_build_array(c, t, m)), '[]') from q;
$$;
revoke execute on function public.nivel_3_dias() from public, anon, authenticated;
grant  execute on function public.nivel_3_dias() to service_role;
