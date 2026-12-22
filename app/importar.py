"""Lee una base de contratos desde Excel (.xlsx) o CSV y la convierte en filas de seguimiento.

Columnas esperadas. Con fila de encabezados el orden no importa; sin encabezados se toma
este orden fijo de columnas:

    1. Cédula
    2. Nombre completo
    3. Zona
    4. Fecha en que vence el contrato
    5. Preaviso entregado (SÍ/NO; opcional)

La fecha acepta AAAA-MM-DD, DD/MM/AAAA o el número de serie de Excel. Las filas con
problemas no detienen la importación: se reportan y el resto se carga.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date, datetime, timedelta

from .schemas import SeguimientoIn

ORDEN = ["cedula", "nombre", "zona", "vence", "preaviso", "cargo", "nro_contrato", "ingreso"]

ALIAS = {
    "cedula": {"cedula", "c c", "cc", "documento", "identificacion", "identidad", "no cedula", "num documento"},
    "nombre": {"nombre", "nombre completo", "trabajador", "empleado", "nombres y apellidos", "nombres"},
    "zona":   {"zona", "ciudad", "municipio"},
    "vence":  {"vence", "vence el", "vence actualmente", "vencimiento", "vencimiento actual",
               "vencimiento del contrato", "fecha de vencimiento", "fecha vencimiento", "fecha vence"},
    "preaviso": {"preaviso", "preaviso entregado", "entregado", "preaviso si no"},
    "cargo":    {"cargo", "descripcion cargo", "descripcion del cargo", "puesto"},
    "nro_contrato": {"n contrato", "nro contrato", "no contrato", "numero contrato",
                     "n de contrato", "nro de contrato", "no de contrato"},
    "ingreso":  {"ingreso", "ingreso contrato original", "fecha ingreso", "fecha contrato",
                 "inicio contrato", "fecha inicio"},
}

SI = {"si", "s", "x", "y", "1", "true", "verdadero", "entregado", "ok", "v"}


def _normalizar(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    plano = re.sub(r"[^a-zA-Z0-9 ]+", " ", plano)
    return re.sub(r"\s+", " ", plano).strip().lower()


def _texto(celda) -> str:
    if celda is None:
        return ""
    if isinstance(celda, float) and celda.is_integer():
        return str(int(celda))
    return str(celda).strip()


def _fecha(celda) -> date | None:
    if celda is None or celda == "":
        return None
    if isinstance(celda, datetime):
        return celda.date()
    if isinstance(celda, date):
        return celda
    if isinstance(celda, (int, float)):
        return date(1899, 12, 30) + timedelta(days=int(celda))   # número de serie de Excel
    s = str(celda).strip()
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})", s)
    if m:
        anio = int(m[3])
        anio += 2000 if anio < 100 else 0
        return date(anio, int(m[2]), int(m[1]))
    raise ValueError(f"fecha no entendida: '{s}' (usa AAAA-MM-DD o DD/MM/AAAA)")


def _si_no(celda) -> bool:
    return _normalizar(_texto(celda)) in SI


def _filas_csv(data: bytes) -> list[list]:
    try:
        texto = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = data.decode("latin-1")
    lineas = [l for l in texto.replace("\r\n", "\n").replace("\r", "\n").split("\n") if l.strip()]
    if not lineas:
        return []
    primera = lineas[0]
    delim = "\t" if primera.count("\t") >= max(primera.count(";"), primera.count(",")) else (
        ";" if primera.count(";") >= primera.count(",") else ",")
    return [fila for fila in csv.reader(lineas, delimiter=delim)]


def _filas_xlsx(data: bytes) -> list[list]:
    from openpyxl import load_workbook

    libro = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        hoja = libro.worksheets[0]
        return [[c for c in fila] for fila in hoja.iter_rows(values_only=True)]
    finally:
        libro.close()


def _encontrar_encabezado(filas: list[list]) -> int | None:
    """Devuelve el índice de la primera fila que contiene al menos 2 columnas reconocidas."""
    for i, fila in enumerate(filas[:10]):   # busca solo en las primeras 10 filas
        encontrados = 0
        for celda in fila:
            clave = _normalizar(_texto(celda))
            for alias in ALIAS.values():
                if clave and clave in alias:
                    encontrados += 1
                    break
        if encontrados >= 2:
            return i
    return None


def _mapear_columnas(filas: list[list]) -> tuple[dict[str, int], list[list]]:
    """Devuelve (clave de columna -> índice, filas de datos).

    Busca la primera fila con ≥2 encabezados conocidos (hasta la fila 10).
    Si no hay encabezados reconocibles, asume el orden fijo de ORDEN.
    """
    idx_enc = _encontrar_encabezado(filas)
    if idx_enc is not None:
        encabezado = filas[idx_enc]
        mapa: dict[str, int] = {}
        for idx, celda in enumerate(encabezado):
            clave = _normalizar(_texto(celda))
            for campo, alias in ALIAS.items():
                if clave and clave in alias:
                    mapa.setdefault(campo, idx)
        return mapa, filas[idx_enc + 1:]
    # Sin encabezado reconocible: orden fijo
    return {campo: i for i, campo in enumerate(ORDEN)}, filas


def _get(fila: list, mapa: dict, campo: str):
    idx = mapa.get(campo, -1)
    return fila[idx] if 0 <= idx < len(fila) else None


def _convertir(filas: list[list]) -> tuple[list[SeguimientoIn], list[dict]]:
    if not filas:
        return [], []
    mapa, datos = _mapear_columnas(filas)
    # Las columnas obligatorias deben estar en el mapa (tras detección de encabezado o por orden fijo)
    inicio = len(filas) - len(datos) + 1
    validas, errores = [], []
    for n, fila in enumerate(datos, start=inicio):
        vacia = all(_texto(c) == "" for c in fila)
        if vacia:
            continue
        try:
            vence = _fecha(_get(fila, mapa, "vence"))
            if vence is None:
                raise ValueError("falta la fecha de vencimiento")
            # nro_contrato: puede venir como número o texto
            nro_raw = _texto(_get(fila, mapa, "nro_contrato"))
            nro_contrato = int(re.sub(r"\D", "", nro_raw)) if re.sub(r"\D", "", nro_raw) else None
            fila_ok = SeguimientoIn.model_validate({
                "cedula":             _texto(_get(fila, mapa, "cedula")),
                "nombre":             _texto(_get(fila, mapa, "nombre")),
                "zona":               _texto(_get(fila, mapa, "zona")),
                "vence":              vence,
                "preaviso_entregado": _si_no(_get(fila, mapa, "preaviso")),
                "cargo":              _texto(_get(fila, mapa, "cargo")),
                "nro_contrato":       nro_contrato,
                "ingreso":            _fecha(_get(fila, mapa, "ingreso")),
            })
            validas.append(fila_ok)
        except Exception as e:
            detalle = str(getattr(e, "msg", e)).removeprefix("Value error, ")
            errores.append({"fila": n, "detalle": detalle or "fila inválida"})
    return validas, errores


def _es_kactus(filas: list[list]) -> bool:
    """Detecta si el archivo es un reporte de KactuS (encabezado en fila 2, col 2 = 'Identificación')."""
    if len(filas) < 2:
        return False
    for fila in filas[:3]:
        for celda in fila:
            if _normalizar(_texto(celda)) in {"identificacion", "identificacion"}:
                return True
    return False


def _convertir_kactus(filas: list[list]) -> tuple[list[SeguimientoIn], list[dict]]:
    """Importa un reporte de KactuS.

    Columnas esperadas (0-indexed, la col 0 siempre está vacía en ese reporte):
      1  Identificación
      2  Nombres
      3  Apellidos
      5  Tipo Contrato  (F=fijo, I=indefinido, L=labor)
      15 Fecha Vencimiento
      19 Centro de Trabajo  (ej. "VISE - GIRARDOT")
      21 Nombre Nivel 2     (ej. "GIRARDOT", "IBAGUÉ", "NEIVA"…) <- zona real

    Solo se importan los contratos con Tipo = F que tengan fecha de vencimiento.
    """
    # Buscar la fila de encabezado (la que tenga "Identificación" o "Identificacion")
    inicio_datos = None
    for i, fila in enumerate(filas):
        for celda in fila:
            if _normalizar(_texto(celda)) in {"identificacion"}:
                inicio_datos = i + 1
                break
        if inicio_datos is not None:
            break
    if inicio_datos is None:
        return [], [{"fila": 1, "detalle": "No se encontró la columna 'Identificación'"}]

    # Mapear columnas por encabezado
    encabezado = filas[inicio_datos - 1]
    idx = {}
    for i, c in enumerate(encabezado):
        clave = _normalizar(_texto(c))
        if clave == "identificacion" and "cedula" not in idx:
            idx["cedula"] = i
        elif clave in {"nombres", "nombre"} and "nombres" not in idx:
            idx["nombres"] = i
        elif clave in {"apellidos", "apellido"} and "apellidos" not in idx:
            idx["apellidos"] = i
        elif clave in {"tipo contrato", "tipo de contrato"} and "tipo" not in idx:
            idx["tipo"] = i
        elif clave in {"fecha vencimiento", "fecha de vencimiento", "vencimiento"} and "vence" not in idx:
            idx["vence"] = i

    # Zona: preferir "Nombre Nivel 2" (ciudad real) si existe, si no usar "Centro de Trabajo"
    for i, c in enumerate(encabezado):
        clave = _normalizar(_texto(c))
        if clave in {"nombre nivel 2", "nivel 2"} and "zona" not in idx:
            idx["zona"] = i
        elif clave in {"centro de trabajo", "centro trabajo"} and "zona" not in idx:
            idx["zona"] = i

    obligatorias = ["cedula", "nombres", "tipo", "vence"]
    faltantes = [k for k in obligatorias if k not in idx]
    if faltantes:
        return [], [{"fila": inicio_datos, "detalle": f"Columnas no encontradas: {', '.join(faltantes)}"}]

    validas, errores = [], []
    for n, fila in enumerate(filas[inicio_datos:], start=inicio_datos + 1):
        vacia = all(_texto(c) == "" for c in fila)
        if vacia:
            continue
        tipo = _normalizar(_texto(fila[idx["tipo"]] if idx["tipo"] < len(fila) else ""))
        if tipo != "f":
            continue   # solo contratos fijos
        try:
            vence = _fecha(fila[idx["vence"]] if idx["vence"] < len(fila) else None)
            if vence is None:
                continue   # fijo sin fecha de vencimiento: se omite silenciosamente
            nombres = _texto(fila[idx["nombres"]] if idx["nombres"] < len(fila) else "")
            apellidos = _texto(fila[idx["apellidos"]] if "apellidos" in idx and idx["apellidos"] < len(fila) else "")
            nombre_completo = f"{nombres} {apellidos}".strip()
            # Limpiar la zona: "VISE - GIRARDOT" -> "GIRARDOT", "IBAGUÉ" -> "IBAGUE"...
            zona_raw = _texto(fila[idx["zona"]] if "zona" in idx and idx["zona"] < len(fila) else "")
            zona = _limpiar_zona_kactus(zona_raw)
            fila_ok = SeguimientoIn.model_validate({
                "cedula": _texto(fila[idx["cedula"]] if idx["cedula"] < len(fila) else ""),
                "nombre": nombre_completo,
                "zona": zona,
                "vence": vence,
                "preaviso_entregado": False,
                "cargo": "",
                "nro_contrato": None,
                "ingreso": None,
            })
            validas.append(fila_ok)
        except Exception as e:
            detalle = str(getattr(e, "msg", e)).removeprefix("Value error, ")
            errores.append({"fila": n, "detalle": detalle or "fila inválida"})
    return validas, errores


def _limpiar_zona_kactus(zona: str) -> str:
    """Convierte zona KactuS a nombre limpio.
    'VISE - GIRARDOT' -> 'Girardot', 'IBAGUÉ' -> 'Ibague', etc.
    """
    if not zona:
        return ""
    # Si tiene " - " tomar la parte después del guion
    if " - " in zona:
        zona = zona.split(" - ", 1)[1].strip()
    # Capitalizar y quitar tildes para estandarizar
    zona = zona.strip().title()
    # Correcciones de tildes habituales
    correcciones = {
        "Ibague": "Ibague", "Ibagué": "Ibague",
        "Bogota": "Bogota", "Bogotá": "Bogota",
        "Bogotá D.C.": "Bogota",
        "San Sebastian De Mariquita": "Mariquita",
        "San Sebastián De Mariquita": "Mariquita",
        "La Dorada": "La Dorada",
        "Fusagasuga": "Fusagasuga", "Fusagasugá": "Fusagasuga",
    }
    return correcciones.get(zona, zona)


def leer_archivo(data: bytes, nombre: str = "") -> tuple[list[SeguimientoIn], list[dict]]:
    """Lee el contenido del archivo (bytes) y devuelve (filas válidas, errores por fila).

    Detecta automáticamente:
    - Reportes de KactuS (.xlsx con encabezado 'Identificación')
    - Excel o CSV estándar con columnas: Cédula, Nombre, Zona, Vence, Preaviso
    """
    ext = (nombre or "").lower()
    filas = _filas_xlsx(data) if ext.endswith((".xlsx", ".xlsm")) else _filas_csv(data)
    if _es_kactus(filas):
        return _convertir_kactus(filas)
    return _convertir(filas)
