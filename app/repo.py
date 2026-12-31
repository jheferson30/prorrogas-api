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
    def _normalizar_zona(nombre: str) -> str:
        """Quita tildes y devuelve en formato título para evitar duplicados (ej: 'Ibague')."""
        import unicodedata
        s = unicodedata.normalize("NFKD", (nombre or "").strip())
        s = "".join(c for c in s if not unicodedata.combining(c))
        return s.title()

    @staticmethod
    def _insertar_zonas(conn, zonas: list[dict]) -> None:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO zonas (zona, centro, direccion, horario, orden) VALUES (%s, %s, %s, %s, %s)",
                [(PostgresRepo._normalizar_zona(z["zona"]), z["centro"], z["direccion"], z["horario"], i)
                 for i, z in enumerate(zonas)],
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
                          cargo, nro_contrato, ingreso, firmada, fecha_firmada
                   FROM seguimiento ORDER BY vence, nombre"""
            ).fetchall()

    def obtener_seguimiento(self, cedula: str) -> dict | None:
        with self.pool.connection() as conn:
            return conn.execute(
                """SELECT cedula, nombre, zona, vence, preaviso_entregado,
                          cargo, nro_contrato, ingreso, firmada
                   FROM seguimiento WHERE cedula = %s""",
                (cedula,),
            ).fetchone()

    def guardar_seguimiento(self, cedula: str, nombre: str, zona: str, vence: date,
                            preaviso_entregado: bool, cargo: str = "",
                            nro_contrato=None, ingreso=None) -> dict:
        zona = self._normalizar_zona(zona)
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
                    preaviso_entregado = CASE
                        WHEN seguimiento.vence <> EXCLUDED.vence THEN FALSE
                        ELSE EXCLUDED.preaviso_entregado
                    END,
                    firmada            = CASE
                        WHEN seguimiento.vence <> EXCLUDED.vence THEN FALSE
                        ELSE seguimiento.firmada
                    END,
                    fecha_firmada      = CASE
                        WHEN seguimiento.vence <> EXCLUDED.vence THEN NULL
                        ELSE seguimiento.fecha_firmada
                    END,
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
                                firmada       = CASE
                                    WHEN seguimiento.vence <> EXCLUDED.vence THEN FALSE
                                    ELSE seguimiento.firmada
                                END,
                                fecha_firmada = CASE
                                    WHEN seguimiento.vence <> EXCLUDED.vence THEN NULL
                                    ELSE seguimiento.fecha_firmada
                                END,
                                actualizado   = now()
                            """,
                            (f.cedula, f.nombre, f.zona, f.vence,
                             f.cargo, f.nro_contrato, f.ingreso),
                        )
                    else:
                        # Excel de alertas: si vence cambió, resetear preaviso y firmada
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
                                firmada            = CASE
                                    WHEN seguimiento.vence <> EXCLUDED.vence THEN FALSE
                                    ELSE seguimiento.firmada
                                END,
                                fecha_firmada      = CASE
                                    WHEN seguimiento.vence <> EXCLUDED.vence THEN NULL
                                    ELSE seguimiento.fecha_firmada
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
                RETURNING cedula, nombre, zona, vence, preaviso_entregado, firmada
                """,
                (entregado, cedula),
            ).fetchone()

    def marcar_firmada(self, cedula: str, firmada: bool) -> dict | None:
        with self.pool.connection() as conn:
            # Si se marca como firmada, intentar actualizar vence con el último fecha_fin
            if firmada:
                ultimo = conn.execute(
                    """
                    SELECT fecha_fin FROM contratos_prorrogas
                    WHERE cedula = %s
                    ORDER BY numero_evento DESC LIMIT 1
                    """,
                    (cedula,),
                ).fetchone()
                if ultimo:
                    # Hay evento registrado — actualizar vencimiento al nuevo ciclo
                    conn.execute(
                        """
                        UPDATE seguimiento SET
                            vence              = %s,
                            preaviso_entregado = FALSE,
                            firmada            = TRUE,
                            fecha_firmada      = now(),
                            actualizado        = now()
                        WHERE cedula = %s
                        """,
                        (ultimo["fecha_fin"], cedula),
                    )
                else:
                    # Sin evento — solo marcar firmada, no tocar vence
                    conn.execute(
                        """
                        UPDATE seguimiento SET
                            firmada       = TRUE,
                            fecha_firmada = now(),
                            actualizado   = now()
                        WHERE cedula = %s
                        """,
                        (cedula,),
                    )
                return conn.execute(
                    "SELECT * FROM seguimiento WHERE cedula = %s", (cedula,)
                ).fetchone()
            return conn.execute(
                """
                UPDATE seguimiento
                   SET firmada       = %s,
                       fecha_firmada = CASE WHEN %s THEN now() ELSE NULL END,
                       actualizado   = now()
                 WHERE cedula = %s
                RETURNING cedula, nombre, zona, vence, preaviso_entregado, firmada, fecha_firmada
                """,
                (firmada, firmada, cedula),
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

    # --- funcionarios (Bloque C) ---
    def guardar_funcionario(self, cedula: str, nombre: str, cargo: str = "",
                            zona: str = "", fecha_ingreso=None,
                            tipo_contrato: str = "F", activo: bool = True,
                            direccion: str = "", correo: str = "",
                            salario: str = "", fecha_nacimiento=None,
                            lugar_nacimiento: str = "",
                            duracion_contrato: int | None = None) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO funcionarios
                    (cedula, nombre, cargo, zona, fecha_ingreso, tipo_contrato, activo,
                     direccion, correo, salario, fecha_nacimiento, lugar_nacimiento, duracion_contrato)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cedula) DO UPDATE SET
                    nombre           = EXCLUDED.nombre,
                    cargo            = EXCLUDED.cargo,
                    zona             = EXCLUDED.zona,
                    fecha_ingreso    = EXCLUDED.fecha_ingreso,
                    tipo_contrato    = EXCLUDED.tipo_contrato,
                    activo           = EXCLUDED.activo,
                    direccion        = EXCLUDED.direccion,
                    correo           = EXCLUDED.correo,
                    salario          = EXCLUDED.salario,
                    fecha_nacimiento = EXCLUDED.fecha_nacimiento,
                    lugar_nacimiento = EXCLUDED.lugar_nacimiento,
                    duracion_contrato = COALESCE(EXCLUDED.duracion_contrato, funcionarios.duracion_contrato),
                    actualizado      = now()
                RETURNING *
                """,
                (cedula, nombre, cargo, zona, fecha_ingreso, tipo_contrato, activo,
                 direccion, correo, salario, fecha_nacimiento, lugar_nacimiento, duracion_contrato),
            ).fetchone()

    def obtener_funcionario(self, cedula: str) -> dict | None:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT * FROM funcionarios WHERE cedula = %s", (cedula,)
            ).fetchone()

    def listar_funcionarios(self, solo_activos: bool = True) -> list[dict]:
        with self.pool.connection() as conn:
            sql = "SELECT * FROM funcionarios"
            if solo_activos:
                sql += " WHERE activo = TRUE"
            sql += " ORDER BY nombre"
            return conn.execute(sql).fetchall()

    def marcar_inactivo(self, cedula: str) -> bool:
        with self.pool.connection() as conn:
            return conn.execute(
                "UPDATE funcionarios SET activo=FALSE, actualizado=now() WHERE cedula=%s RETURNING cedula",
                (cedula,),
            ).fetchone() is not None

    # --- contratos_prorrogas (Bloque C) ---
    def registrar_evento_contrato(self, cedula: str, fecha_inicio,
                                  fecha_fin, duracion_meses: int,
                                  tipo: str = "prorroga",
                                  nro_contrato: int | None = None) -> dict | None:
        """Inserta un evento de contrato/prórroga. Calcula numero_evento automáticamente.
        Si ya existe (cedula, fecha_fin) no hace nada (idempotente)."""
        with self.pool.connection() as conn:
            # Asegurar que el funcionario existe
            conn.execute(
                """
                INSERT INTO funcionarios (cedula, nombre, zona)
                SELECT cedula, nombre, zona FROM seguimiento WHERE cedula = %s
                ON CONFLICT (cedula) DO NOTHING
                """,
                (cedula,),
            )
            fila_siguiente = conn.execute(
                "SELECT COALESCE(MAX(numero_evento) + 1, 0) AS n FROM contratos_prorrogas WHERE cedula = %s",
                (cedula,),
            ).fetchone()
            siguiente = fila_siguiente["n"] if fila_siguiente else 0
            return conn.execute(
                """
                INSERT INTO contratos_prorrogas
                    (cedula, numero_evento, tipo, fecha_inicio, fecha_fin,
                     duracion_meses, nro_contrato)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cedula, fecha_fin) DO NOTHING
                RETURNING *
                """,
                (cedula, siguiente, tipo, fecha_inicio, fecha_fin,
                 duracion_meses, nro_contrato),
            ).fetchone()

    def contar_prorrogas(self, cedula: str) -> int:
        """Cuenta cuántos eventos de tipo 'prorroga' o 'contrato_1_ano' tiene la cédula. Máximo 5."""
        with self.pool.connection() as conn:
            fila = conn.execute(
                """
                SELECT COUNT(*) AS n FROM contratos_prorrogas
                WHERE cedula = %s AND tipo IN ('prorroga', 'contrato_1_ano', 'prorroga_previa')
                """,
                (cedula,),
            ).fetchone()
            n = fila["n"] if fila else 0
            if n == 0:
                # Sin eventos registrados: calcular desde fecha_ingreso + duracion_contrato + vence
                func = conn.execute(
                    "SELECT fecha_ingreso, duracion_contrato FROM funcionarios WHERE cedula = %s",
                    (cedula,),
                ).fetchone()
                seg = conn.execute(
                    "SELECT vence FROM seguimiento WHERE cedula = %s",
                    (cedula,),
                ).fetchone()
                if func and func["fecha_ingreso"] and func["duracion_contrato"] and seg and seg["vence"]:
                    from datetime import date as _date
                    ingreso = func["fecha_ingreso"]
                    duracion = func["duracion_contrato"]
                    vence = seg["vence"]
                    if hasattr(ingreso, "date"): ingreso = ingreso.date()
                    if hasattr(vence, "date"): vence = vence.date()
                    meses_total = (vence.year - ingreso.year) * 12 + (vence.month - ingreso.month)
                    periodos = round(meses_total / duracion)
                    n = max(0, periodos)  # 0=inicial, 1=primera prórroga, etc.
            return min(n, 5)

    def ajustar_prorrogas_previas(self, cedula: str, cantidad: int) -> None:
        """Ajusta el número total de prórrogas a 'cantidad'.
        Borra los eventos tipo 'prorroga_previa' y crea los que falten para llegar a 'cantidad',
        descontando los eventos reales (prorroga, contrato_1_ano) que ya existen."""
        from datetime import date, timedelta
        with self.pool.connection() as conn:
            with conn.transaction():
                # Contar eventos reales (no previas)
                fila = conn.execute(
                    """
                    SELECT COUNT(*) AS n FROM contratos_prorrogas
                    WHERE cedula = %s AND tipo IN ('prorroga', 'contrato_1_ano')
                    """,
                    (cedula,),
                ).fetchone()
                reales = fila["n"] if fila else 0
                # Borrar todas las previas
                conn.execute(
                    "DELETE FROM contratos_prorrogas WHERE cedula = %s AND tipo = 'prorroga_previa'",
                    (cedula,),
                )
                # Crear solo las previas necesarias para llegar al total pedido
                previas_necesarias = max(0, cantidad - reales)
                if previas_necesarias > 0:
                    hoy = date.today()
                    with conn.cursor() as cur:
                        cur.executemany(
                            """
                            INSERT INTO contratos_prorrogas
                                (cedula, numero_evento, tipo, fecha_inicio, fecha_fin, duracion_meses)
                            VALUES (%s, %s, 'prorroga_previa', %s, %s, 6)
                            ON CONFLICT (cedula, fecha_fin) DO NOTHING
                            """,
                            [
                                (cedula, i,
                                 hoy - timedelta(days=365*(previas_necesarias-i)),
                                 hoy - timedelta(days=365*(previas_necesarias-i)-180))
                                for i in range(previas_necesarias)
                            ],
                        )

    def historial_funcionario(self, cedula: str) -> list[dict]:
        """Devuelve todos los eventos contractuales ordenados cronológicamente."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM contratos_prorrogas
                WHERE cedula = %s ORDER BY numero_evento
                """,
                (cedula,),
            ).fetchall()
            # Marcar prórrogas previas como estimadas para que el frontend las distinga
            result = []
            for r in rows:
                d = dict(r)
                if d.get("tipo") == "prorroga_previa":
                    d["estimada"] = True
                result.append(d)
            return result

    def importar_funcionarios(self, filas) -> None:
        """Sincroniza la tabla funcionarios desde una importación masiva."""
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO funcionarios (cedula, nombre, cargo, zona, fecha_ingreso, duracion_contrato)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (cedula) DO UPDATE SET
                        nombre            = EXCLUDED.nombre,
                        cargo             = EXCLUDED.cargo,
                        zona              = EXCLUDED.zona,
                        fecha_ingreso     = EXCLUDED.fecha_ingreso,
                        duracion_contrato = COALESCE(EXCLUDED.duracion_contrato, funcionarios.duracion_contrato),
                        actualizado       = now()
                    """,
                    [(f.cedula, f.nombre, f.cargo, f.zona, f.ingreso,
                      getattr(f, "duracion_contrato", None)) for f in filas],
                )

    # --- clientes (Bloque F) ---
    def listar_clientes(self) -> list[dict]:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT * FROM clientes ORDER BY orden, id"
            ).fetchall()

    def guardar_cliente(self, nombre_corto: str, nombre_completo: str = "",
                        nro_contrato: str = "", direccion: str = "",
                        ciudad: str = "", orden: int = 0) -> dict:
        with self.pool.connection() as conn:
            return conn.execute(
                """
                INSERT INTO clientes
                    (nombre_corto, nombre_completo, nro_contrato, direccion, ciudad, orden)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                RETURNING *
                """,
                (nombre_corto, nombre_completo, nro_contrato, direccion, ciudad, orden),
            ).fetchone()

    def actualizar_cliente(self, id: int, nombre_corto: str, nombre_completo: str,
                           nro_contrato: str, direccion: str, ciudad: str) -> dict | None:
        with self.pool.connection() as conn:
            return conn.execute(
                """
                UPDATE clientes SET
                    nombre_corto    = %s,
                    nombre_completo = %s,
                    nro_contrato    = %s,
                    direccion       = %s,
                    ciudad          = %s
                WHERE id = %s
                RETURNING *
                """,
                (nombre_corto, nombre_completo, nro_contrato, direccion, ciudad, id),
            ).fetchone()

    def borrar_cliente(self, id: int) -> bool:
        with self.pool.connection() as conn:
            return conn.execute(
                "DELETE FROM clientes WHERE id = %s RETURNING id", (id,)
            ).fetchone() is not None

    def reemplazar_clientes(self, clientes: list[dict]) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM clientes")
                with conn.cursor() as cur:
                    cur.executemany(
                        """
                        INSERT INTO clientes
                            (nombre_corto, nombre_completo, nro_contrato, direccion, ciudad, orden)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        [(c["nombre_corto"], c["nombre_completo"], c["nro_contrato"],
                          c["direccion"], c["ciudad"], i)
                         for i, c in enumerate(clientes)],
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
        import unicodedata
        def _norm(s):
            s = unicodedata.normalize("NFKD", (s or "").strip())
            return "".join(c for c in s if not unicodedata.combining(c)).title()
        with self._lock:
            self._seg[cedula] = dict(cedula=cedula, nombre=nombre, zona=_norm(zona), vence=vence,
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

    def marcar_firmada(self, cedula, firmada):
        with self._lock:
            if cedula not in self._seg:
                return None
            self._seg[cedula]["firmada"] = firmada
            return dict(self._seg[cedula])

    def borrar_seguimiento(self, cedula):
        with self._lock:
            return self._seg.pop(cedula, None) is not None

    def registrar_historial(self, **d):
        with self._lock:
            self._hist.append(d)

    # --- funcionarios (Bloque C) ---
    def guardar_funcionario(self, cedula, nombre, cargo="", zona="",
                            fecha_ingreso=None, tipo_contrato="F", activo=True,
                            direccion="", correo="", salario="",
                            fecha_nacimiento=None, lugar_nacimiento="",
                            duracion_contrato=None):
        with self._lock:
            self._funcionarios = getattr(self, "_funcionarios", {})
            prev = self._funcionarios.get(cedula, {})
            self._funcionarios[cedula] = dict(
                cedula=cedula, nombre=nombre, cargo=cargo,
                zona=zona, fecha_ingreso=fecha_ingreso,
                tipo_contrato=tipo_contrato, activo=activo,
                direccion=direccion, correo=correo, salario=salario,
                fecha_nacimiento=fecha_nacimiento,
                lugar_nacimiento=lugar_nacimiento,
                duracion_contrato=duracion_contrato if duracion_contrato is not None
                                  else prev.get("duracion_contrato"),
            )

    def obtener_funcionario(self, cedula):
        self._funcionarios = getattr(self, "_funcionarios", {})
        v = self._funcionarios.get(cedula)
        return dict(v) if v else None

    def listar_funcionarios(self, solo_activos=True):
        self._funcionarios = getattr(self, "_funcionarios", {})
        filas = list(self._funcionarios.values())
        if solo_activos:
            filas = [f for f in filas if f.get("activo", True)]
        return sorted(filas, key=lambda f: f["nombre"])

    def marcar_inactivo(self, cedula):
        self._funcionarios = getattr(self, "_funcionarios", {})
        if cedula in self._funcionarios:
            self._funcionarios[cedula]["activo"] = False
            return True
        return False

    # --- contratos_prorrogas (Bloque C) ---
    def registrar_evento_contrato(self, cedula, fecha_inicio, fecha_fin,
                                  duracion_meses, tipo="prorroga", nro_contrato=None):
        self._contratos = getattr(self, "_contratos", [])
        existe = any(c["cedula"] == cedula and c["fecha_fin"] == fecha_fin
                     for c in self._contratos)
        if existe:
            return None
        siguiente = sum(1 for c in self._contratos
                        if c["cedula"] == cedula and c["tipo"] in ("prorroga", "contrato_1_ano"))
        evento = dict(cedula=cedula, numero_evento=siguiente, tipo=tipo,
                      fecha_inicio=fecha_inicio, fecha_fin=fecha_fin,
                      duracion_meses=duracion_meses, nro_contrato=nro_contrato,
                      preaviso_entregado=False)
        self._contratos.append(evento)
        return evento

    def contar_prorrogas(self, cedula):
        self._contratos = getattr(self, "_contratos", [])
        return min(sum(1 for c in self._contratos
                   if c["cedula"] == cedula and c["tipo"] in ("prorroga", "contrato_1_ano", "prorroga_previa")), 5)

    def ajustar_prorrogas_previas(self, cedula, cantidad):
        from datetime import date, timedelta
        self._contratos = getattr(self, "_contratos", [])
        self._contratos = [c for c in self._contratos if not (c["cedula"]==cedula and c["tipo"]=="prorroga_previa")]
        hoy = date.today()
        for i in range(cantidad):
            self._contratos.append(dict(
                cedula=cedula, numero_evento=i, tipo="prorroga_previa",
                fecha_inicio=hoy-timedelta(days=365*(cantidad-i)),
                fecha_fin=hoy-timedelta(days=365*(cantidad-i)-180),
                duracion_meses=6, nro_contrato=None, preaviso_entregado=False,
            ))

    def historial_funcionario(self, cedula):
        self._contratos = getattr(self, "_contratos", [])
        return sorted([c for c in self._contratos if c["cedula"] == cedula],
                      key=lambda c: c["numero_evento"])

    def importar_funcionarios(self, filas):
        self._funcionarios = getattr(self, "_funcionarios", {})
        for f in filas:
            self._funcionarios[f.cedula] = dict(
                cedula=f.cedula, nombre=f.nombre, cargo=f.cargo,
                zona=f.zona, fecha_ingreso=f.ingreso,
                tipo_contrato="F", activo=True,
            )

    # --- clientes (Bloque F) ---
    def listar_clientes(self):
        self._clientes = getattr(self, "_clientes", [])
        return list(self._clientes)

    def reemplazar_clientes(self, clientes):
        self._clientes = list(clientes)


def crear_repo(backend: str, url: str):
    if backend == "memory":
        return MemoryRepo()
    return PgRepo(url)
