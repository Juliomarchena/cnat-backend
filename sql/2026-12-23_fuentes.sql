-- CNAT · tabla sources · 23/12/2026 · acompaña al backend v2.6.0
-- Ejecutar DESPUÉS de publicar el backend. No borra filas: las descartadas pasan a 'inactive'.
begin;

-- Conectadas
update sources set fetch_mode='realtime', fetch_interval_seconds=600, status='active', api_type='json_api', url='https://www.jma.go.jp/bosai/map.html#contents=earthquake_map&lang=en',
  descripcion='Agencia Meteorológica de Japón. Sismos de magnitud 4 o más en Japón y su entorno.' where id='jma_sismo';
update sources set fetch_mode='realtime', fetch_interval_seconds=600, status='active', api_type='json_api',
  descripcion='Agencia Meteorológica de Japón. Alarmas, advertencias y pronósticos oficiales de tsunami para las costas japonesas.' where id='jma_tsunami';
update sources set fetch_mode='realtime', fetch_interval_seconds=600, status='active', api_type='json_api', url='https://data.bmkg.go.id/gempabumi/',
  descripcion='BMKG, agencia oficial de meteorología y geofísica de Indonesia. Últimos sismos de magnitud 5 o más. Fuente: BMKG.' where id='bmkg';
update sources set fetch_mode='realtime', fetch_interval_seconds=600, status='active', api_type='json_api',
  descripcion='Geoscience Australia. Sismos de magnitud 4 o más en el Pacífico, revisados por sus analistas.' where id='ga';
update sources set fetch_mode='realtime', fetch_interval_seconds=600, status='active',
  descripcion='Instituto Oceanográfico y Antártico de la Armada del Ecuador. Boletines de su Centro Nacional de Alerta de Tsunamis.' where id='inocar';
update sources set fetch_mode='realtime', fetch_interval_seconds=600, status='active',
  descripcion='Dirección General Marítima de Colombia. Boletines de su Centro Nacional de Alerta de Tsunami.' where id='dimar';

-- Funcionaban con el letrero equivocado
update sources set fetch_mode='realtime', fetch_interval_seconds=300, api_type='json_api', url='https://x.com/Sismos_Peru_IGP',
  descripcion='Instituto Geofísico del Perú. Reportes sísmicos oficiales, leídos cada minuto de su cuenta en X.' where id='igp';

-- Descartadas
update sources set status='inactive', descripcion='Retirada el 23/12/2026: su página pide comprobar que el visitante es humano. Chile queda cubierto por EMSC, USGS y PTWC.' where id='snam';
update sources set status='inactive', descripcion='Retirada el 23/12/2026: su página pide comprobar que el visitante es humano. Ecuador queda cubierto por INOCAR, USGS y EMSC.' where id='igepn';
update sources set status='inactive', descripcion='Retirada el 23/12/2026: no entrega sus datos fuera de su página. Kamchatka queda cubierta por USGS, JMA y Geoscience Australia.' where id='russia';
update sources set status='inactive', descripcion='Retirada el 23/12/2026: informa sobre asteroides, no sobre sismos ni tsunamis.' where id='nasa_neo';

commit;

-- Para volver atrás: update sources set fetch_mode='pending', status='active' where id in ('jma_sismo','jma_tsunami','bmkg','ga','inocar','dimar','igp','igepn','russia','nasa_neo');
--                    update sources set fetch_mode='daily',   status='active' where id='snam';
