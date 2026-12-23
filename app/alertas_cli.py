"""Alertas en la consola (sirve para programarlas con cron o el Programador de tareas de Windows).

    python -m app.alertas_cli            # próximos 90 días
    python -m app.alertas_cli --dias 60
Sale con código 1 si hay algo urgente (preaviso pendiente o contrato vencido).
"""
import argparse
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from .alertas import URGENTES, armar_alertas
from .config import BACKEND, DATABASE_URL
from .docs import fecha_texto
from .repo import crear_repo

_BOGOTA = ZoneInfo("America/Bogota")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=90)
    args = ap.parse_args()

    hoy = datetime.now(_BOGOTA).date()

    repo = crear_repo(BACKEND, DATABASE_URL)
    repo.abrir()
    try:
        r = armar_alertas(repo.listar_seguimiento(), args.dias, hoy)
    finally:
        repo.cerrar()

    print(f"Alertas al {fecha_texto(r['hoy'])}  |  preaviso por entregar: {r['resumen']['preaviso_por_entregar']}"
          f"  |  firmas en 15 días: {r['resumen']['firmas_en_15_dias']}  |  vencidos: {r['resumen']['vencidos']}")
    for x in r["items"]:
        print(f"- [{x['estado']}] {x['nombre']} (C.C. {x['cedula']}) · preaviso {fecha_texto(x['fecha_preaviso'])}"
              f" · vence {fecha_texto(x['vence'])} · firmar cláusula {fecha_texto(x['fecha_firma'])}")
    if not r["items"]:
        print("Nada por atender en este periodo.")
    return 1 if any(x["clase"] in URGENTES for x in r["items"]) else 0


if __name__ == "__main__":
    sys.exit(main())
