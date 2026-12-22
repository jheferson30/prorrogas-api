"""Verificación puntual de la carga masiva: se ejecuta DENTRO del contenedor de la API.

    docker compose cp scripts/verificar_importar.py api:/tmp/v.py
    docker compose exec -T api python /tmp/v.py

Sube un CSV con encabezado (con una fila mala y una zona desconocida), un CSV sin
encabezado en el orden fijo y un .xlsx, y luego lista el seguimiento.
"""
import io
import json
import urllib.error
import urllib.request
from datetime import date

from openpyxl import Workbook

BASE = "http://127.0.0.1:8000"


def post(path, data, headers=None):
    req = urllib.request.Request(BASE + path, data=data, method="POST",
                                 headers=headers or {"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


csv_encabezado = (
    "Cedula,Nombre,Zona,Vence,Preaviso entregado\n"
    "1.098765432,ana maria torres,Girardot,28/04/2027,SI\n"
    "1098765433,Luis Restrepo,Bogota,15/03/2027,\n"
    "1098765434,Fecha Invalida,Girardot,nolafecha,NO\n"
    "1098765439,Solo Nombre\n"
).encode("utf-8")
print("CSV con encabezado:", post("/api/seguimiento/importar?archivo=base.csv", csv_encabezado))

csv_orden = (
    "1098765435,Pedro Gomez,Girardot,2027-02-10,NO\n"
    "1098765432,Duplicado Actualizado,Girardot,2027-05-01,SI\n"
).encode("utf-8")
print("CSV orden fijo:", post("/api/seguimiento/importar?archivo=base2.csv", csv_orden))

libro = Workbook()
hoja = libro.active
hoja.append(["Nombre", "Cedula", "Vence", "Zona"])          # encabezados en otro orden
hoja.append(["Maria Xlsx", "1098765436", date(2027, 6, 30), "Girardot"])
hoja.append(["Preaviso Ya Entregado", "1098765437", "2027-01-15", "Girardot", "SI"])
buf = io.BytesIO()
libro.save(buf)
print("XLSX:", post("/api/seguimiento/importar?archivo=base.xlsx", buf.getvalue()))

with urllib.request.urlopen(BASE + "/api/seguimiento") as r:
    filas = json.loads(r.read())
print("SEGUIMIENTO:", len(filas))
for f in filas:
    print("  ", f)

esperadas = {"1098765432": ("DUPLICADO ACTUALIZADO", "2027-05-01"),
             "1098765433": ("LUIS RESTREPO", "2027-03-15"),
             "1098765435": ("PEDRO GOMEZ", "2027-02-10"),
             "1098765436": ("MARIA XLSX", "2027-06-30"),
             "1098765437": ("PREAVISO YA ENTREGADO", "2027-01-15"),
             "1098765432": ("DUPLICADO ACTUALIZADO", "2027-05-01")}
mapa = {f["cedula"]: f for f in filas}
fallos = [c for c, (nom, vence) in esperadas.items()
          if mapa.get(c, {}).get("nombre") != nom or mapa.get(c, {}).get("vence") != vence]
malas = [c for c in ("1098765434", "1098765439") if c in mapa]
print("RESULTADO:", "TODO BIEN" if not fallos and not malas else f"FALLOS {fallos} MALAS {malas}")
