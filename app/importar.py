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

ORDEN = ["cedula", "nombre", "zona", "vence", "preaviso", "cargo", "nro_contrato", "ingreso", "duracion_contrato"]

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
    "duracion_contrato": {"duracion contrato", "duracion inicial", "meses contrato inicial",
                          "duracion del contrato", "meses iniciales", "meses"},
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
            dur_raw = _texto(_get(fila, mapa, "duracion_contrato"))
            dur_num = re.sub(r"\D", "", dur_raw)
            duracion = int(dur_num) if dur_num and int(dur_num) in (2, 4, 6) else None
            fila_ok = SeguimientoIn.model_validate({
                "cedula":             _texto(_get(fila, mapa, "cedula")),
                "nombre":             _texto(_get(fila, mapa, "nombre")),
                "zona":               _texto(_get(fila, mapa, "zona")),
                "vence":              vence,
                "preaviso_entregado": _si_no(_get(fila, mapa, "preaviso")),
                "cargo":              _texto(_get(fila, mapa, "cargo")),
                "nro_contrato":       nro_contrato,
                "ingreso":            _fecha(_get(fila, mapa, "ingreso")),
                "duracion_contrato":  duracion,
            })
            validas.append(fila_ok)
        except Exception as e:
            detalle = str(getattr(e, "msg", e)).removeprefix("Value error, ")
            errores.append({"fila": n, "detalle": detalle or "fila inválida"})
    return validas, errores


def _es_kactus(filas: list[list]) -> bool:
    """Detecta reporte KactuS: exige TANTO 'Identificación' COMO 'Tipo Contrato'
    en alguna de las primeras 5 filas. Un CSV genérico con solo 'Identificación'
    no activa esta rama."""
    if len(filas) < 2:
        return False
    for fila in filas[:5]:
        textos = {_normalizar(_texto(c)) for c in fila}
        if "identificacion" in textos and "tipo contrato" in textos:
            return True
    return False


def _convertir_kactus(filas: list[list]) -> tuple[list[SeguimientoIn], list[dict]]:
    """Importa un reporte de KactuS (KNmContr).

    Columnas leídas (por nombre, no por posición):
      Identificación      → cédula
      Nombres + Apellidos → nombre completo
      Tipo Contrato       → solo F se importa
      Fecha Vencimiento   → vence
      Nombre Nivel 2      → zona (SIEMPRE esta columna; nunca "Centro de Trabajo")
      Descripción Cargo   → cargo
      Nro. Contrato       → nro_contrato
      Fecha Contrato      → ingreso

    preaviso_entregado siempre None (no tocar el valor existente en la BD).
    """
    # Buscar la fila de encabezado
    inicio_datos = None
    for i, fila in enumerate(filas):
        textos = [_normalizar(_texto(c)) for c in fila]
        if "identificacion" in textos and "tipo contrato" in textos:
            inicio_datos = i + 1
            break
    if inicio_datos is None:
        return [], [{"fila": 1, "detalle": "No se encontró el encabezado de KactuS"}]

    encabezado = filas[inicio_datos - 1]
    idx: dict[str, int] = {}
    for i, c in enumerate(encabezado):
        clave = _normalizar(_texto(c))
        def _set(campo, claves):
            if campo not in idx and clave in claves:
                idx[campo] = i
        _set("cedula",       {"identificacion"})
        _set("nombres",      {"nombres", "nombre"})
        _set("apellidos",    {"apellidos", "apellido"})
        _set("tipo",         {"tipo contrato", "tipo de contrato"})
        _set("vence",        {"fecha vencimiento", "fecha de vencimiento", "vencimiento"})
        # Zona: SOLO "Nombre Nivel 2" — nunca "Centro de Trabajo"
        _set("zona",         {"nombre nivel 2", "nivel 2", "nombre nivel2"})
        # Campos nuevos
        _set("cargo",        {"descripcion cargo", "descripcion del cargo", "descripcion del puesto"})
        _set("nro_contrato", {"nro contrato", "nro. contrato", "numero contrato", "n contrato"})
        _set("ingreso",      {"fecha contrato", "fecha inicio", "fecha ingreso", "ingreso"})

    faltantes = [k for k in ("cedula", "nombres", "tipo", "vence") if k not in idx]
    if faltantes:
        return [], [{"fila": inicio_datos,
                     "detalle": f"Columnas KactuS no encontradas: {', '.join(faltantes)}"}]

    validas, errores = [], []
    for n, fila in enumerate(filas[inicio_datos:], start=inicio_datos + 1):
        if all(_texto(c) == "" for c in fila):
            continue
        tipo = _normalizar(_texto(fila[idx["tipo"]] if idx["tipo"] < len(fila) else ""))
        if tipo != "f":
            continue
        try:
            vence = _fecha(fila[idx["vence"]] if idx["vence"] < len(fila) else None)
            if vence is None:
                continue   # fijo sin fecha: omitir silenciosamente
            nombres   = _texto(fila[idx["nombres"]]   if idx["nombres"]   < len(fila) else "")
            apellidos = _texto(fila[idx["apellidos"]] if "apellidos" in idx and idx["apellidos"] < len(fila) else "")
            nombre_completo = f"{nombres} {apellidos}".strip()
            zona_raw = _texto(fila[idx["zona"]] if "zona" in idx and idx["zona"] < len(fila) else "")
            zona = _normalizar_zona(zona_raw)
            nro_raw = _texto(fila[idx["nro_contrato"]] if "nro_contrato" in idx and idx["nro_contrato"] < len(fila) else "")
            nro = int(re.sub(r"\D", "", nro_raw)) if re.sub(r"\D", "", nro_raw) else None
            cargo = _texto(fila[idx["cargo"]] if "cargo" in idx and idx["cargo"] < len(fila) else "")
            ingreso = _fecha(fila[idx["ingreso"]] if "ingreso" in idx and idx["ingreso"] < len(fila) else None)
            fila_ok = SeguimientoIn.model_validate({
                "cedula":             _texto(fila[idx["cedula"]] if idx["cedula"] < len(fila) else ""),
                "nombre":             nombre_completo,
                "zona":               zona,
                "vence":              vence,
                "preaviso_entregado": None,   # no tocar el valor existente
                "cargo":              cargo,
                "nro_contrato":       nro,
                "ingreso":            ingreso,
            })
            validas.append(fila_ok)
        except Exception as e:
            detalle = str(getattr(e, "msg", e)).removeprefix("Value error, ")
            errores.append({"fila": n, "detalle": detalle or "fila inválida"})
    return validas, errores


def leer_archivo(data: bytes, nombre: str = "") -> tuple[list[SeguimientoIn], list[dict]]:
    """Lee el contenido del archivo (bytes) y devuelve (filas válidas, errores por fila).

    Detecta automáticamente:
    - Reportes de KactuS (encabezado con 'Identificación' + 'Tipo Contrato')
    - Excel o CSV estándar con columnas: Cédula, Nombre, Zona, Vence, Preaviso
    """
    ext = (nombre or "").lower()
    filas = _filas_xlsx(data) if ext.endswith((".xlsx", ".xlsm")) else _filas_csv(data)
    if _es_kactus(filas):
        return _convertir_kactus(filas)
    return _convertir(filas)


def _normalizar_zona(zona: str) -> str:
    """Normaliza el nombre de zona: quita prefijo 'VISE - ', capitaliza título,
    quita tildes para comparación uniforme.
    'VISE - GIRARDOT' -> 'Girardot'
    'IBAGUÉ' -> 'Ibague'
    'San Sebastián de Mariquita' -> 'Mariquita'
    """
    if not zona:
        return ""
    if " - " in zona:
        zona = zona.split(" - ", 1)[1].strip()
    zona = zona.strip().title()
    # Tabla de correcciones (título con tilde → sin tilde, o abreviatura)
    correcciones = {
        "Ibagué": "Ibague",
        "Bogotá": "Bogota",
        "Bogotá D.C.": "Bogota",
        "San Sebastián De Mariquita": "Mariquita",
        "San Sebastian De Mariquita": "Mariquita",
        "Fusagasugá": "Fusagasuga",
        "Saldaña": "Saldana",
        "Espinal": "Espinal",
        "Coello": "Coello",
        "Melgar": "Melgar",
        "Pitalito": "Pitalito",
        "Florencia": "Florencia",
        "Neiva": "Neiva",
        "Girardot": "Girardot",
        "La Dorada": "La Dorada",
        "La Mesa": "La Mesa",
    }
    return correcciones.get(zona, zona)


def normalizar_zona_busqueda(zona: str) -> str:
    """Versión para comparar: quita tildes y pone minúsculas.
    'Ibagué' == 'Ibague' == 'IBAGUE' todos dan 'ibague'.
    """
    return _normalizar(zona)
