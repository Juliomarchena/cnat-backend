-- CNAT · agitación en la costa por la ola larga · acompaña al backend v2.8.0. Va antes que el código. No borra ni cambia datos.
alter table public.wave_estimates add column if not exists costa jsonb;
alter table public.wave_models    add column if not exists costa jsonb;
-- Agitación que midió cada mareógrafo: desviación del nivel por minuto respecto de su media de 11 minutos, mediana de cada tramo de 6 h (cm)
create or replace function public.agitacion_costa(p_desde date) returns jsonb
language sql stable set search_path = '' as $$
  with u as (
    select h.station_code c, date_bin('6 hours', h.hour_start at time zone 'America/Lima', timestamp '2026-01-01') t, h.hour_start,
           x.v - avg(x.v) over (partition by h.station_code, h.hour_start order by x.i rows between 5 preceding and 5 following) r
    from public.sea_level_hourly h, unnest(h.values_m) with ordinality x(v, i)
    where h.hour_start >= p_desde and h.sensor = 'rad' and x.v is not null
      and h.station_code in ('call','chan','chimb','lobos','mata','paita','pisco','salav','sjuan')),
  s as (select c, t, stddev(r) hf from u group by c, t, hour_start having count(*) >= 45),
  q as (select c, t, round((percentile_cont(0.5) within group (order by hf) * 100)::numeric, 2) hf, count(*) n from s group by 1, 2)
  select coalesce(jsonb_agg(jsonb_build_array(c, to_char(t, 'YYYY-MM-DD"T"HH24:MI'), hf, n) order by t, c), '[]') from q;
$$;
revoke execute on function public.agitacion_costa(date) from public, anon, authenticated;
grant  execute on function public.agitacion_costa(date) to service_role;

-- Lo que se agita ahora: mediana de las últimas 3 horas con datos, por puerto → [[puerto, cm, última hora]]
create or replace function public.agitacion_ahora() returns jsonb
language sql stable set search_path = '' as $$
  with u as (
    select h.station_code c, h.hour_start hs, x.v - avg(x.v) over (partition by h.station_code, h.hour_start order by x.i rows between 5 preceding and 5 following) r
    from public.sea_level_hourly h, unnest(h.values_m) with ordinality x(v, i)
    where h.hour_start >= now() - interval '4 hours' and h.sensor = 'rad' and x.v is not null
      and h.station_code in ('call','chan','chimb','lobos','mata','paita','pisco','salav','sjuan')),
  s as (select c, hs, stddev(r) hf from u group by c, hs having count(*) >= 30),
  q as (select c, round((percentile_cont(0.5) within group (order by hf) * 100)::numeric, 2) hf, max(hs) hs from s group by c having count(*) >= 2)
  select coalesce(jsonb_agg(jsonb_build_array(c, hf, hs)), '[]') from q;
$$;
revoke execute on function public.agitacion_ahora() from public, anon, authenticated;
grant  execute on function public.agitacion_ahora() to service_role;
