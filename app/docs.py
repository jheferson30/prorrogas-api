"""Fechas de la prórroga y generación de los 3 documentos Word a partir de las plantillas."""
import calendar
import io
import re
import unicodedata
import zipfile
from datetime import date, timedelta
from xml.sax.saxutils import escape

from .config import TEMPLATES_DIR

MESES = [
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]

# clave -> nombre base del archivo
DOCUMENTOS = {
    "renov": "Clausula adicional prorroga",
    "preaviso": "Preaviso",
    "trabajador": "Otro si preaviso trabajador",
}


# ---------- fechas ----------
def fecha_texto(d: date) -> str:
    """28 de Abril de 2027"""
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def fin_de_prorroga(inicio: date, meses: int) -> date:
    """Inicio + N meses - 1 día. Si el día de inicio no existe en el mes final
    (p. ej. 31 de agosto + 6 meses), el vencimiento es el último día de ese mes."""
    total = inicio.month - 1 + meses
    anio, mes = inicio.year + total // 12, total % 12 + 1
    ultimo = calendar.monthrange(anio, mes)[1]
    if inicio.day > ultimo:
        return date(anio, mes, ultimo)
    return date(anio, mes, inicio.day) - timedelta(days=1)


def calcular_fechas(vence_actual: date, meses: int, dias_preaviso: int) -> dict:
    inicio = vence_actual + timedelta(days=1)
    nuevo = fin_de_prorroga(inicio, meses)
    return {
        "inicio": inicio,
        "nuevo_vencimiento": nuevo,
        "fecha_preaviso": nuevo - timedelta(days=dias_preaviso),
        "fecha_firma": inicio,
    }


def formatear_cedula(digitos: str) -> str:
    solo = re.sub(r"\D", "", digitos or "")
    return re.sub(r"(?<=\d)(?=(\d{3})+$)", ".", solo)


# ---------- documentos ----------
def construir_valores(*, nombre, cedula, num_contrato, ciudad, zona, meses,
                      fecha_contrato, inicio, nuevo_vencimiento, fecha_preaviso, fecha_firma) -> dict:
    """Valores que reemplazan los marcadores {{...}} de las plantillas.
    `zona` es un dict con centro, direccion y horario."""
    blanco = lambda n: "_" * n  # noqa: E731  (queda en blanco para escribir a mano)
    return {
        "CIUDAD": ciudad,
        "NOMBRE": nombre,
        "CEDULA": formatear_cedula(cedula),
        "NUM_CONTRATO": num_contrato or blanco(8),
        "FECHA_PREAVISO": fecha_texto(fecha_preaviso),
        "FECHA_VENC": fecha_texto(nuevo_vencimiento),
        "CENTRO": zona["centro"],
        "DIRECCION": zona["direccion"],
        "HORARIO": zona["horario"],
        "FECHA_PRORROGA": fecha_texto(inicio),
        "DURACION": "1 mes" if meses == 1 else f"{meses} meses",
        "FECHA_NUEVA_VENC": fecha_texto(nuevo_vencimiento),
        "DIA_CONTRATO": str(fecha_contrato.day) if fecha_contrato else blanco(3),
        "MES_CONTRATO": MESES[fecha_contrato.month - 1] if fecha_contrato else blanco(12),
        "ANIO_CONTRATO": str(fecha_contrato.year) if fecha_contrato else blanco(6),
        "DIA_FIRMA": str(fecha_firma.day),
        "MES_FIRMA": MESES[fecha_firma.month - 1],
        "ANIO_FIRMA": str(fecha_firma.year),
    }


_MARCADOR = re.compile(r"\{\{(\w+)\}\}")


def rellenar(clave: str, valores: dict) -> bytes:
    """Abre la plantilla .docx, reemplaza los marcadores y devuelve el .docx nuevo."""
    ruta = TEMPLATES_DIR / f"{clave}.docx"
    salida = io.BytesIO()
    with zipfile.ZipFile(ruta) as zin, zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            datos = zin.read(item.filename)
            if item.filename == "word/document.xml":
                xml = datos.decode("utf-8")
                xml = _MARCADOR.sub(lambda m: escape(str(valores.get(m.group(1), ""))), xml)
                datos = xml.encode("utf-8")
            zout.writestr(item, datos, compress_type=zipfile.ZIP_DEFLATED)
    return salida.getvalue()


def nombre_seguro(texto: str) -> str:
    """Solo letras, números, espacios y . _ - (para nombres de archivo)."""
    limpio = re.sub(r"[^\w .-]", "", unicodedata.normalize("NFC", texto), flags=re.UNICODE)
    return re.sub(r"\s+", " ", limpio).strip()


def nombre_archivo(clave: str, trabajador: str) -> str:
    return f"{DOCUMENTOS[clave]} - {nombre_seguro(trabajador)}.docx"


def generar_zip(valores: dict, trabajador: str) -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
        for clave in DOCUMENTOS:
            z.writestr(nombre_archivo(clave, trabajador), rellenar(clave, valores))
    return salida.getvalue()
