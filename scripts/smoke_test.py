"""Prueba de humo contra la API ya encendida:  python scripts/smoke_test.py [http://127.0.0.1:8000]
OJO: crea y luego borra un contrato de prueba con cédula 9999999999."""
import io
import json
import sys
import urllib.error
import urllib.request
import zipfile

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")


def call(metodo, ruta, cuerpo=None):
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    req = urllib.request.Request(BASE + ruta, data=datos, method=metodo, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def ok(cond, texto):
    print(("OK   " if cond else "FALLÓ"), texto)
    if not cond:
        sys.exit(1)


s, _, b = call("GET", "/api/salud")
ok(s == 200 and json.loads(b)["ok"], "salud")
s, _, b = call("GET", "/api/zonas")
zonas = json.loads(b)
ok(s == 200 and len(zonas) >= 1, f"zonas ({len(zonas)})")

doc = {"nombre": "prueba humo", "cedula": "9.999.999.999", "zona": zonas[0]["zona"], "meses": 6,
       "vence_actual": "2026-10-28", "fecha_contrato": "2025-10-29", "registrar": True}
s, h, b = call("POST", "/api/documentos/zip", doc)
ok(s == 200 and len(zipfile.ZipFile(io.BytesIO(b)).namelist()) == 3, "zip con 3 documentos")
s, h, b = call("POST", "/api/documentos/preaviso", doc)
ok(s == 200 and b[:2] == b"PK", "preaviso .docx")
s, _, b = call("POST", "/api/documentos/zip", {**doc, "zona": "NoExiste"})
ok(s == 422, "zona inexistente -> 422: " + json.loads(b)["detail"])
s, _, b = call("POST", "/api/documentos/zip", {**doc, "cedula": "abc"})
ok(s == 422, "cédula inválida -> 422")

s, _, b = call("GET", "/api/alertas?dias=365&hoy=2027-03-30")
al = json.loads(b)
mio = [x for x in al["items"] if x["cedula"] == "9999999999"]
ok(s == 200 and mio and mio[0]["fecha_preaviso"] == "2027-03-24" and mio[0]["clase"] == "warn",
   "alerta del contrato registrado (preaviso 24-mar-2027)")
s, _, _ = call("PATCH", "/api/seguimiento/9999999999/preaviso", {"entregado": True})
ok(s == 200, "marcar preaviso entregado")
s, _, b = call("GET", "/api/alertas?dias=365&hoy=2027-03-30")
ok([x for x in json.loads(b)["items"] if x["cedula"] == "9999999999"][0]["clase"] == "ok", "pasa a 'ok'")
s, _, _ = call("DELETE", "/api/seguimiento/9999999999")
ok(s == 204, "borrar contrato de prueba")
s, _, _ = call("DELETE", "/api/seguimiento/9999999999")
ok(s == 404, "borrar de nuevo -> 404")
print("Todo bien.")
