-- Seis desbordes que encontró el barrido de prensa y faltaban en el registro. Solo agrega datos.
insert into public.desbordes (puerto, desde, hasta, lugar, fuente)
select v.* from (values
 ('salav', date '2026-06-08', date '2026-06-09', 'Trujillo y malecón de Pacasmayo', 'Perú 21, Agencia Andina, El Comercio, Infobae'),
 ('pisco', date '2026-11-20', date '2026-11-20', 'Playa El Chaco, Paracas', 'Canal N, América TV'),
 ('call',  date '2026-11-21', date '2026-11-21', 'Plaza Grau, Callao', 'Canal N, Exitosa Noticias'),
 ('chimb', date '2026-11-23', date '2026-11-24', 'Playa El Dorado y Tortugas', 'Agencia Andina, Diario de Chimbote'),
 ('salav', date '2026-11-24', date '2026-11-25', 'Muelle de Huanchaco y malecón de Pacasmayo', 'América TV, Exitosa Noticias, Infobae'),
 ('call',  date '2026-11-28', date '2026-11-28', 'Malecón de Miraflores y Barranco', 'El Comercio, Trome')
) v(puerto, desde, hasta, lugar, fuente)
where not exists (select 1 from public.desbordes d where d.puerto = v.puerto and d.desde <= v.hasta and d.hasta >= v.desde);
