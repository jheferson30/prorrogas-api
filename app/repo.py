"""Acceso a datos. PgRepo guarda en PostgreSQL; MemoryRepo es solo para demostración y pruebas."""
from __future__ import annotations

import copy
import threading
from datetime import date

from .config import SCHEMA_FILE, ZONAS_INICIALES


class PgRepo:
    def __init__(self, url: str):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self.nombre = "postgres"
        self.pool = ConnectionPool(
            url, min_size=1, max_size=5, kwargs={"row_factory": dict_row}, open=False
        )

    # --- ciclo de vida ---
    def abrir(self) -> None:
        self.pool.open(wait=True, timeout=15)
        with self.pool.connection() as conn:
            conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
            hay = conn.execute("SELECT count(*) AS n FROM zonas").fetchone()["n"]
            if hay == 0:
                self._insertar_zonas(conn, ZONAS_INICIALES)

    def cerrar(self) -> None:
        self.pool.close()

    def ping(self) -> bool:
        with self.pool.connection() as conn:
            conn.execute("SELECT 1")
        return True

    # --- zonas ---
    @staticmethod
    def _insertar_zonas(conn, zonas: list[dict]) -> None:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO zonas (zona, centro, direccion, horario, orden) VALUES (%s, %s, %s, %s, %s)",
                [(z["zona"], z["centro"], z["direccion"], z["horario"], i) for i, z in enumerate(zonas)],
            )

    def listar_zonas(self) -> list[dict]:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT zona, centro, direccion, horario FROM zonas ORDER BY orden, id"
            ).fetchall()

    def reemplazar_zonas(self, zonas: list[dict]) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM zonas")
                self._insertar_zonas(conn, zonas)

    def obtener_zona(self, nombre: str) -> dict | None:
        with self.pool.connection() as conn:
            # Comparación sin tildes: normaliza ambos lados con unaccent-like
            return conn.execute(
                """
                SELECT zona, centro, direccion, horario
                FROM zonas
                WHERE lower(translate(zona,
                    'áéíóúàèìòùäëïöüâêîôûãõñÁÉÍÓÚÀÈÌÒÙÄËÏÖÜÂÊÎÔÛÃÕÑ',
                    'aeiouaeiouaeiouaeiouaonAEIOUAEIOUAEIOUAEIOUAON'))
                    = lower(translate(%s,
                    'áéíóúàèìòùäëïöüâêîôûãõñÁÉÍÓÚÀÈÌÒÙÄËÏÖÜÂÊÎÔÛÃÕÑ',
                    'aeiouaeiouaeiouaeiouaonAEIOUAEIOUAEIOUAEIOUAON'))
                ORDER BY orden, id LIMIT 1
                """,
                (nombre,),
            ).fetchone()

    # --- seguimiento ---
    def listar_seguimiento(self) -> list[dict]:
        with self.pool.connection() as conn:
            return conn.execute(
                """SELECT cedula, nombre, zona, vence, preaviso_entregado,
                          cargo, nro_contrato, ingreso
                   FROM seguimiento ORDER BY vence, nombre"""
            ).fetchall()

    def obtener_seguimiento(self, cedula: str) -> dict | None:
        with self.pool.connection() as conn:
            return conn.execute(
                """SELECT cedula, nombre, zona, vence, preaviso_entregado,
                          cargo, nro_contrato, ingreso
                   FROM seguimiento WHERE cedula = %s""",
                (cedula,),
            ).fetchone()

    def guardar_seguimiento(self, cedula: str, nombre: str, zona: str, vence: date,
                            preaviso_entregado: bool, cargo: str = "",
                            nro_contrato=None, ingreso=None) -> dict:
        with self.pool.connection() as conn:
            return conn.execute(
                """
                INSERT INTO seguimiento (cedula, nombre, zona, vence, preaviso_entregado,
                                         cargo, nro_contrato, ingreso)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cedula) DO UPDATE SET
                    nombre             = EXCLUDED.nombre,
                    zona               = EXCLUDED.zona,
                    vence              = EXCLUDED.vence,
                    preaviso_entregado = EXCLUDED.preaviso_entregado,
                    cargo              = EXCLUDED.cargo,
                    nro_contrato       = EXCLUDED.nro_contrato,
                    ingreso            = EXCLUDED.ingreso,
                    actualizado        = now()
                RETURNING cedula, nombre, zona, vence, preaviso_entregado,
                          cargo, nro_contrato, ingreso
                """,
                (cedula, nombre, zona, vence, preaviso_entregado, cargo, nro_contrato, ingreso),
            ).fetchone()

    def importar_seguimiento(self, filas) -> None:
        """Carga masiva: upsert por cédula.

        Reglas:
        - Si la cédula no existía → inserta todo.
        - Si existía y vence cambió → actualiza todo, resetea preaviso_entregado a False.
        - Si existía y vence NO cambió → actualiza nombre/zona/cargo/nro_contrato/ingreso
          pero CONSERVA preaviso_entregado (no lo toca).
        - preaviso_entregado = None en la fila significa "no tocar" (viene de KactuS).
        """
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                for f in filas:
                    if f.preaviso_entregado is None:
                        # KactuS: no tocar preaviso_entregado nunca
                        cur.execute(
                            """
                            INSERT INTO seguimiento
                                (cedula, nombre, zona, vence, preaviso_entregado,
                                 cargo, nro_contrato, ingreso)
                            VALUES (%s, %s, %s, %s, FALSE, %s, %s, %s)
                            ON CONFLICT (cedula) DO UPDATE SET
                                nombre        = EXCLUDED.nombre,
                                zona          = EXCLUDED.zona,
                                vence         = EXCLUDED.vence,
                                cargo         = EXCLUDED.cargo,
                                nro_contrato  = EXCLUDED.nro_contrato,
                                ingreso       = EXCLUDED.ingreso,
                                actualizado   = now()
                            """,
                            (f.cedula, f.nombre, f.zona, f.vence,
                             f.cargo, f.nro_contrato, f.ingreso),
                        )
                    else:
                        # Excel de alertas: si vence cambió, resetear preaviso
                        cur.execute(
                            """
                            INSERT INTO seguimiento
                                (cedula, nombre, zona, vence, preaviso_entregado,
                                 cargo, nro_contrato, ingreso)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (cedula) DO UPDATE SET
                                nombre             = EXCLUDED.nombre,
                                zona               = EXCLUDED.zona,
                                cargo              = EXCLUDED.cargo,
                                nro_contrato       = EXCLUDED.nro_contrato,
                                ingreso            = EXCLUDED.ingreso,
                                vence              = EXCLUDED.vence,
                                preaviso_entregado = CASE
                                    WHEN seguimiento.vence <> EXCLUDED.vence
                                    THEN FALSE
                                    ELSE EXCLUDED.preaviso_entregado
                                END,
                                actualizado        = now()
                            """,
                            (f.cedula, f.nombre, f.zona, f.vence, f.preaviso_entregado,
                             f.cargo, f.nro_contrato, f.ingreso),
                        )

    def marcar_preaviso(self, cedula: str, entregado: bool) -> dict | None:
        with self.pool.connection() as conn:
            return conn.execute(
                """
                UPDATE seguimiento SET preaviso_entregado = %s, actualizado = now()
                WHERE cedula = %s
                RETURNING cedula, nombre, zona, vence, preaviso_entregado
                """,
                (entregado, cedula),
            ).fetchone()

    def borrar_seguimiento(self, cedula: str) -> bool:
        with self.pool.connection() as conn:
            return conn.execute(
                "DELETE FROM seguimiento WHERE cedula = %s RETURNING cedula", (cedula,)
            ).fetchone() is not None

    # --- historial ---
    def registrar_historial(self, **d) -> None:
        """Inserta una fila en el historial solo si no existe ya (cédula, nuevo_vencimiento)."""
        with self.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO prorrogas
                    (cedula, nombre, zona, meses, inicio, nuevo_vencimiento, fecha_preaviso)
                VALUES
                    (%(cedula)s, %(nombre)s, %(zona)s, %(meses)s,
                     %(inicio)s, %(nuevo_vencimiento)s, %(fecha_preaviso)s)
                ON CONFLICT (cedula, nuevo_vencimiento) DO NOTHING
                """,
                d,
            )


class MemoryRepo:
    """Misma interfaz que PgRepo, guardando en memoria. NO es para uso real."""

    def __init__(self):
        self.nombre = "memory"
        self._lock = threading.Lock()
        self._zonas = copy.deepcopy(ZONAS_INICIALES)
        self._seg: dict[str, dict] = {}
        self._hist: list[dict] = []

    def abrir(self) -> None: ...
    def cerrar(self) -> None: ...
    def ping(self) -> bool: return True

    def listar_zonas(self):
        with self._lock:
            return copy.deepcopy(self._zonas)

    def reemplazar_zonas(self, zonas):
        with self._lock:
            self._zonas = copy.deepcopy(zonas)

    def obtener_zona(self, nombre):
        import unicodedata
        def _n(s):
            return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()
        with self._lock:
            for z in self._zonas:
                if _n(z["zona"]) == _n(nombre):
                    return dict(z)
        return None

    def listar_seguimiento(self):
        with self._lock:
            return sorted((dict(v) for v in self._seg.values()), key=lambda r: (r["vence"], r["nombre"]))

    def obtener_seguimiento(self, cedula: str) -> dict | None:
        with self._lock:
            v = self._seg.get(cedula)
            return dict(v) if v else None

    def guardar_seguimiento(self, cedula, nombre, zona, vence, preaviso_entregado,
                            cargo="", nro_contrato=None, ingreso=None):
        with self._lock:
            self._seg[cedula] = dict(cedula=cedula, nombre=nombre, zona=zona, vence=vence,
                                     preaviso_entregado=preaviso_entregado,
                                     cargo=cargo, nro_contrato=nro_contrato, ingreso=ingreso)
            return dict(self._seg[cedula])

    def importar_seguimiento(self, filas):
        with self._lock:
            for f in filas:
                prev = self._seg.get(f.cedula)
                if f.preaviso_entregado is None:
                    # KactuS: conservar preaviso si ya existía
                    preaviso = prev["preaviso_entregado"] if prev else False
                else:
                    # Excel: resetear si vence cambió
                    if prev and prev["vence"] != f.vence:
                        preaviso = False
                    else:
                        preaviso = f.preaviso_entregado
                self._seg[f.cedula] = dict(
                    cedula=f.cedula, nombre=f.nombre, zona=f.zona, vence=f.vence,
                    preaviso_entregado=preaviso,
                    cargo=f.cargo, nro_contrato=f.nro_contrato, ingreso=f.ingreso,
                )

    def registrar_historial(self, **d):
        with self._lock:
            existe = any(
                h["cedula"] == d["cedula"] and h["nuevo_vencimiento"] == d["nuevo_vencimiento"]
                for h in self._hist
            )
            if not existe:
                self._hist.append(d)

    def marcar_preaviso(self, cedula, entregado):
        with self._lock:
            if cedula not in self._seg:
                return None
            self._seg[cedula]["preaviso_entregado"] = entregado
            return dict(self._seg[cedula])

    def borrar_seguimiento(self, cedula):
        with self._lock:
            return self._seg.pop(cedula, None) is not None

    def registrar_historial(self, **d):
        with self._lock:
            self._hist.append(d)


def crear_repo(backend: str, url: str):
    if backend == "memory":
        return MemoryRepo()
    return PgRepo(url)
