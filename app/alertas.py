"""Reglas de las alertas: cuándo entregar el preaviso y cuándo firmar la cláusula."""
from datetime import date, timedelta

from .config import PREAVISO_DIAS

URGENTES = ("warn", "bad")


def clasificar(vence: date, preaviso_entregado: bool, hoy: date,
               pre_dias: int = PREAVISO_DIAS, firmada: bool = False) -> dict:
    fecha_pre  = vence - timedelta(days=pre_dias)
    fecha_firma = vence + timedelta(days=1)
    d_v   = (vence      - hoy).days
    d_pre = (fecha_pre  - hoy).days
    d_f   = (fecha_firma - hoy).days

    if firmada:
        estado, clase = "Firmada", "firmada"
    elif d_v < 0:
        estado, clase = "Vencido sin renovar", "bad"
    elif preaviso_entregado:
        estado, clase = "Preaviso entregado", "ok"
    elif d_pre <= 0:
        estado, clase = ("Entregar preaviso hoy" if d_pre == 0 else "Preaviso pendiente"), "warn"
    else:
        estado, clase = "Al día", "idle"

    return {
        "estado":        estado,
        "clase":         clase,
        "fecha_preaviso": fecha_pre,
        "fecha_firma":    fecha_firma,
        "dias_preaviso":  d_pre,
        "dias_vence":     d_v,
        "dias_firma":     d_f,
    }


def armar_alertas(filas: list[dict], dias: int, hoy: date) -> dict:
    """filas: registros de seguimiento.

    Devuelve:
      - vencidos:     SIEMPRE visibles, fuera del filtro de horizonte (E1)
      - items:        contratos dentro del horizonte que no están firmados
      - firmas_hoy:   los que firman hoy o mañana (para el banner E3)
    """
    vencidos = []
    dentro   = []
    firmados = []

    for f in filas:
        firmada = f.get("firmada", False)
        c = clasificar(f["vence"], f["preaviso_entregado"], hoy,
                       firmada=firmada)
        fila = {**f, **c}
        if firmada:
            firmados.append(fila)
        elif c["clase"] == "bad":
            vencidos.append(fila)          # vencidos siempre visibles (E1)
        elif c["dias_vence"] <= dias:
            dentro.append(fila)

    dentro.sort(key=lambda x: (x["dias_vence"], x["nombre"]))
    vencidos.sort(key=lambda x: (x["dias_vence"], x["nombre"]))

    todos_activos = vencidos + dentro

    # E3: firmas hoy y mañana (banner de urgencia)
    firmas_hoy     = [x for x in todos_activos if x["dias_firma"] == 0]
    firmas_manana  = [x for x in todos_activos if x["dias_firma"] == 1]

    mas_adelante = sum(
        1 for f in filas
        if not f.get("firmada", False)
        and (f["vence"] - hoy).days > dias
        and (f["vence"] - hoy).days >= 0
    )

    return {
        "hoy":      hoy,
        "dias":     dias,
        "resumen": {
            "preaviso_por_entregar": sum(1 for x in todos_activos if x["clase"] == "warn"),
            "firmas_en_15_dias":     sum(1 for x in todos_activos
                                         if x["dias_vence"] >= 0 and x["dias_firma"] <= 15),
            "vencidos":              len(vencidos),
        },
        "vencidos":      vencidos,       # E1: siempre visibles
        "items":         dentro,         # dentro del horizonte
        "firmas_hoy":    firmas_hoy,     # E3: banner
        "firmas_manana": firmas_manana,  # E3: banner
        "mas_adelante":  mas_adelante,
    }
