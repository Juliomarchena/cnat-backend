-- CNAT · registro de desbordes, para que los límites de «¿Podría salirse el mar?» aprendan · acompaña al backend v2.10.0. Va antes que el código.
create table if not exists public.desbordes (
  id         bigint generated always as identity primary key,
  puerto     text not null check (puerto in ('paita','salav','chimb','chan','call','pisco','sjuan','mata')),
  desde      date not null check (desde >= date '2026-04-01'),
  hasta      date not null,
  hora       smallint check (hora between 0 and 23),
  lugar      text not null check (length(lugar) between 3 and 120),
  fuente     text not null check (length(fuente) between 3 and 500),
  anulado    boolean not null default false,          -- nada se borra: lo que esté mal se anula
  creado_por uuid references auth.users(id) on delete set null,
  creado     timestamptz not null default now(),
  check (hasta between desde and desde + 14));
alter table public.desbordes enable row level security;
revoke all on public.desbordes from anon, authenticated;
grant select on public.desbordes to authenticated;
drop policy if exists "lectura usuarios activos" on public.desbordes;
create policy "lectura usuarios activos" on public.desbordes for select to authenticated
  using (exists (select 1 from public.cnat_users u where u.id = (select auth.uid()) and u.active));

-- Solo un administrador activo registra o anula
create or replace function public.registrar_desborde(p_puerto text, p_desde date, p_hasta date, p_hora int, p_lugar text, p_fuente text) returns bigint
language plpgsql security definer set search_path = '' as $$
declare v bigint;
begin
  if not exists (select 1 from public.cnat_users u where u.id = (select auth.uid()) and u.active and u.role = 'admin') then
    raise exception 'Solo un administrador puede registrar un desborde' using errcode = '42501';
  end if;
  if coalesce(p_hasta, p_desde) > (now() at time zone 'America/Lima')::date then
    raise exception 'La fecha no puede ser futura' using errcode = '22023';
  end if;
  insert into public.desbordes (puerto, desde, hasta, hora, lugar, fuente, creado_por)
  values (p_puerto, p_desde, coalesce(p_hasta, p_desde), p_hora, trim(p_lugar), trim(p_fuente), (select auth.uid())) returning id into v;
  return v;
end $$;
create or replace function public.anular_desborde(p_id bigint, p_anulado boolean) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if not exists (select 1 from public.cnat_users u where u.id = (select auth.uid()) and u.active and u.role = 'admin') then
    raise exception 'Solo un administrador puede anular un desborde' using errcode = '42501';
  end if;
  update public.desbordes set anulado = p_anulado where id = p_id;
end $$;
revoke execute on function public.registrar_desborde(text, date, date, int, text, text), public.anular_desborde(bigint, boolean) from public, anon;
grant  execute on function public.registrar_desborde(text, date, date, int, text, text), public.anular_desborde(bigint, boolean) to authenticated;

alter table public.wave_models add column if not exists limites jsonb;

-- Los nueve episodios con que se probó el aviso. Las fechas salen de la prensa, que casi nunca da la hora.
insert into public.desbordes (puerto, desde, hasta, lugar, fuente)
select * from (values
 ('chimb', date '2026-06-08', date '2026-06-09', 'Malecón de Chimbote', 'https://www.infobae.com/peru/2026/06/09/olas-de-hasta-cinco-metros-en-chimbote-en-video-captan-como-inunda-malecon-y-sorprende-a-turistas/'),
 ('call',  date '2026-10-30', date '2026-10-31', 'Plaza Grau, Callao', 'https://ventanillatv.pe/oleaje-anomalo-salida-del-mar-plaza-grau-callao-marina-de-guerra/'),
 ('pisco', date '2026-11-21', date '2026-11-27', 'San Andrés y El Chaco, Paracas', 'https://diariolaopinion.pe/2026/11/24/oleaje-inunda-playas-de-paracas-y-san-andres-y-obliga-a-suspender-salidas-maritimas/'),
 ('call',  date '2026-11-23', date '2026-11-26', 'Costa Verde y La Punta', 'https://www.infobae.com/peru/2026/11/24/fuerte-oleaje-alcanza-la-pista-de-la-costa-verde-en-miraflores-y-obliga-a-cerrar-tramo-de-la-via-en-el-callao/'),
 ('paita', date '2026-11-23', date '2026-11-27', 'Balneario de Colán', 'https://andina.pe/agencia/noticia-oleaje-anomalo-causa-danos-e-inunda-viviendas-colan-advierten-incremento-intensidad-1101564.aspx'),
 ('paita', date '2026-12-13', date '2026-12-14', 'Balneario de Colán', 'https://m.panamericana.pe/buenosdiasperu/nacionales/478760-declaran-alerta-roja-fuerte-oleaje-arrasa-viviendas-balneario-colan'),
 ('chimb', date '2026-12-13', date '2026-12-14', 'Chimbote y Tortugas', 'https://diariodechimbote.com/2026/12/14/fuerte-oleaje-en-chimbote-y-tortugas/'),
 ('pisco', date '2026-12-13', date '2026-12-14', 'Carretera Pisco-Paracas', 'https://m.panamericana.pe/buenosdiasperu/nacionales/478824-pisco-oleaje-anomalo-afecta-carretera-conecta-pisco-paracas'),
 ('pisco', date '2026-12-23', date '2026-12-23', 'Puerto de San Andrés', 'Noticiero de televisión visto por Julio Marchena: el mar se llevó varias chalanas')
) v(puerto, desde, hasta, lugar, fuente)
where not exists (select 1 from public.desbordes);
