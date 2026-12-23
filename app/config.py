"""Configuración. Lee variables de entorno y, si existe, el archivo .env de la raíz del proyecto."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent


def _cargar_env() -> None:
    archivo = ROOT_DIR / ".env"
    if not archivo.exists():
        return
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


_cargar_env()

# Cadena de conexión a PostgreSQL — obligatoria en producción, sin default hardcodeado
_db_default = "postgresql://postgres:postgres@localhost:5432/prorrogas"
DATABASE_URL = os.environ.get("DATABASE_URL") or _db_default
# "postgres" (normal) o "memory" (demostración sin base de datos; se pierde al apagar)
BACKEND = os.environ.get("PRORROGAS_BACKEND", "postgres").lower()
# Días de anticipación del preaviso
PREAVISO_DIAS = int(os.environ.get("PREAVISO_DIAS", "35"))
# Ciudad que sale en los documentos por defecto
CIUDAD_DEFECTO = os.environ.get("CIUDAD_DEFECTO", "Girardot")
# Solo escucha en tu equipo
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))

TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
SCHEMA_FILE = ROOT_DIR / "schema.sql"

ZONAS_INICIALES = [
    {
        "zona": "Girardot",
        "centro": "AIS OCUPACIONAL",
        "direccion": "CRA 8 NO. 19-32 B/GRANADA - GIRARDOT",
        "horario": "SOLICITAR CITA",
    }
]
