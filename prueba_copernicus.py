"""prueba_copernicus.py — v1.0 · Lee Copernicus Marine y guarda el resultado y los tiempos. MICROHELP © 2026"""
import os, json, time, sys, subprocess, resource
from olas_comparacion import CELDAS
os.makedirs("salida", exist_ok=True)
inf = {"clave_presente": bool(os.getenv("COPERNICUSMARINE_SERVICE_PASSWORD")), "pasos": []}
for nombre, a, b in (("corta", "2026-12-20", "2026-12-24"), ("serie", "2025-11-10", "2026-12-24"), ("normal", "2023-01-01", "2026-01-01")):
    t = time.time()
    r = subprocess.run([sys.executable, "olas_copernicus.py", a, b], input=json.dumps(CELDAS), capture_output=True, text=True)
    try: d = json.loads(r.stdout)
    except ValueError: d = {"_error": f"codigo {r.returncode}"}
    inf["pasos"].append({"paso": nombre, "seg": round(time.time() - t), "mb_max": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024,
                         "error": d.get("_error"), "puertos": {k: len(v) for k, v in d.items()} if "_error" not in d else None})
    print(inf["pasos"][-1], flush=True)
    if "_error" in d: break
    json.dump(d, open(f"salida/{nombre}.json", "w"))
open("salida/CREDITO.txt", "w").write("Generated using E.U. Copernicus Marine Service Information; https://doi.org/10.48670/moi-00017\n")
json.dump(inf, open("salida/informe.json", "w"), indent=1)
