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
    """filas: registros de seguimiento."""
    vencidos = []
    dentro   = []
    firmados = []
    con_preaviso = []  # preaviso entregado, aún no firmado, fuera del horizonte

    for f in filas:
        firmada = f.get("firmada", False)
        c = clasificar(f["vence"], f["preaviso_entregado"], hoy, firmada=firmada)
        fila = {**f, **c}
        if firmada:
            firmados.append(fila)
        elif c["clase"] == "bad":
            vencidos.append(fila)
        elif c["dias_vence"] <= dias:
            dentro.append(fila)
        elif f.get("preaviso_entregado"):
            # Fuera del horizonte pero preaviso ya entregado — mostrar en su pestaña
            con_preaviso.append(fila)

    dentro.sort(key=lambda x: (x["dias_vence"], x["nombre"]))
    vencidos.sort(key=lambda x: (x["dias_vence"], x["nombre"]))

    todos_activos = vencidos + dentro

    firmas_hoy    = [x for x in todos_activos if x["dias_firma"] == 0]
    firmas_manana = [x for x in todos_activos if x["dias_firma"] == 1]

    # Firmados en los últimos 30 días
    firmados_recientes = []
    for f in firmados:
        fecha_f = f.get("fecha_firmada")
        if fecha_f:
            # fecha_firmada puede ser datetime o string
            from datetime import datetime as _dt
            if hasattr(fecha_f, "date"):
                df = fecha_f.date()
            else:
                try:
                    df = _dt.fromisoformat(str(fecha_f)).date()
                except Exception:
                    df = hoy
            if (hoy - df).days <= 30:
                firmados_recientes.append(f)
        else:
            # Si no tiene fecha (registros anteriores), mostrar igual
            firmados_recientes.append(f)

    firmados_recientes.sort(key=lambda x: str(x.get("fecha_firmada") or ""), reverse=True)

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
        "vencidos":           vencidos,
        "items":              dentro,
        "con_preaviso":       con_preaviso,
        "firmados_recientes": firmados_recientes,
        "firmas_hoy":         firmas_hoy,
        "firmas_manana":      firmas_manana,
        "mas_adelante":       mas_adelante,
    }
