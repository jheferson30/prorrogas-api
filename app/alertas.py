"""Reglas de las alertas: cuándo entregar el preaviso y cuándo firmar la cláusula."""
from datetime import date, timedelta

from .config import PREAVISO_DIAS

URGENTES = ("warn", "bad")


def clasificar(vence: date, preaviso_entregado: bool, hoy: date, pre_dias: int = PREAVISO_DIAS) -> dict:
    fecha_pre = vence - timedelta(days=pre_dias)   # día de entregar el preaviso
    fecha_firma = vence + timedelta(days=1)         # día de firmar la cláusula (inicio de la prórroga)
    d_v = (vence - hoy).days
    d_pre = (fecha_pre - hoy).days
    d_f = (fecha_firma - hoy).days

    if d_v < 0:
        estado, clase = "Vencido sin renovar", "bad"
    elif not preaviso_entregado and d_pre <= 0:
        estado, clase = ("Entregar preaviso hoy" if d_pre == 0 else "Preaviso pendiente"), "warn"
    elif preaviso_entregado:
        estado, clase = "Preaviso entregado", "ok"
    else:
        estado, clase = "Al día", "idle"

    return {
        "estado": estado,
        "clase": clase,
        "fecha_preaviso": fecha_pre,
        "fecha_firma": fecha_firma,
        "dias_preaviso": d_pre,
        "dias_vence": d_v,
        "dias_firma": d_f,
    }


def armar_alertas(filas: list[dict], dias: int, hoy: date) -> dict:
    """filas: registros de `seguimiento`. Devuelve resumen + lista visible (ordenada por vencimiento)."""
    todos = []
    for f in filas:
        c = clasificar(f["vence"], f["preaviso_entregado"], hoy)
        todos.append({**f, **c})
    todos.sort(key=lambda x: (x["dias_vence"], x["nombre"]))
    visibles = [x for x in todos if x["dias_vence"] <= dias]
    return {
        "hoy": hoy,
        "dias": dias,
        "resumen": {
            "preaviso_por_entregar": sum(1 for x in todos if x["clase"] == "warn"),
            "firmas_en_15_dias": sum(1 for x in todos if x["dias_vence"] >= 0 and x["dias_firma"] <= 15),
            "vencidos": sum(1 for x in todos if x["clase"] == "bad"),
        },
        "mas_adelante": len(todos) - len(visibles),
        "items": visibles,
    }
