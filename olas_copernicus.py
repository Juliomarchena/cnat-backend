"""
olas_copernicus.py — v1.1
CNAT · Olas del modelo MFWAM (Météo-France) leídas directo de Copernicus Marine. MICROHELP © 2026

Producto GLOBAL_ANALYSISFORECAST_WAV_001_027, DOI 10.48670/moi-00017 · VHM0 = altura significativa (m) · VTPK = período del pico (s).
Solo lo usa olas_trabajo.py en GitHub Actions: en la prueba real llegó a 1.8 GB de memoria y no cabe en Render.
"""

DATASET = "cmems_mod_glo_wav_anfc_0.083deg_PT3H-i"
RADIO   = 0.15   # grados alrededor del punto: se toma la celda de mar más cercana


def leer(puntos, desde, hasta):
    import copernicusmarine          # solo existe en GitHub Actions
    """{puerto: (lat, lon)} → {puerto: {"2026-12-01T00": [altura, período]}}"""
    lats, lons = [p[0] for p in puntos.values()], [p[1] for p in puntos.values()]
    ds = copernicusmarine.open_dataset(
        dataset_id=DATASET, variables=["VHM0", "VTPK"], service="arco-time-series",
        minimum_latitude=min(lats) - 0.5, maximum_latitude=max(lats) + 0.5,
        minimum_longitude=min(lons) - 0.5, maximum_longitude=max(lons) + 0.5,
        start_datetime=f"{desde}T00:00:00", end_datetime=f"{hasta}T23:59:59")
    out = {}
    for p, (lat, lon) in puntos.items():
        caja = ds.sel(latitude=slice(lat - RADIO, lat + RADIO), longitude=slice(lon - RADIO, lon + RADIO)).load()
        celdas = sorted(((float(a) - lat) ** 2 + (float(o) - lon) ** 2, i, j)
                        for i, a in enumerate(caja.latitude.values) for j, o in enumerate(caja.longitude.values))
        for _, i, j in celdas:
            h, t = caja.VHM0.isel(latitude=i, longitude=j).values, caja.VTPK.isel(latitude=i, longitude=j).values
            if (h == h).any():       # celda de mar
                horas = caja.time.values.astype("datetime64[h]").astype(str)
                out[p] = {k: [round(float(a), 3), round(float(b), 2) if b == b else None] for k, a, b in zip(horas, h, t) if a == a}
                break
        del caja
    return out

