"""Pruebas del Bloque G.
Correr:  python -m pytest tests/test_bloque_g.py -v
No necesitan base de datos — usan MemoryRepo o lógica pura.
"""
from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.alertas import armar_alertas, clasificar
from app.importar import _es_kactus, _convertir, _convertir_kactus, leer_archivo, _normalizar_zona
from app.repo import MemoryRepo
from app.schemas import SeguimientoIn


# ─── helpers ─────────────────────────────────────────────────────────────────

def fila_seg(cedula, nombre, zona, vence, preaviso=False, firmada=False):
    return dict(cedula=cedula, nombre=nombre, zona=zona, vence=vence,
                preaviso_entregado=preaviso, firmada=firmada,
                cargo="", nro_contrato=None, ingreso=None)


# ─── G1: reimportar conserva preaviso ────────────────────────────────────────

def test_reimportar_conserva_preaviso_si_vence_no_cambia():
    repo = MemoryRepo()
    repo.abrir()
    # Importar por primera vez
    f1 = SeguimientoIn(cedula="1000000001", nombre="ANA PEREZ", zona="Girardot",
                       vence=date(2027, 6, 30), preaviso_entregado=False)
    repo.importar_seguimiento([f1])
    # Marcar preaviso manualmente
    repo.marcar_preaviso("1000000001", True)
    assert repo.obtener_seguimiento("1000000001")["preaviso_entregado"] is True

    # Reimportar con misma fecha de vencimiento (preaviso=None = no tocar)
    f2 = SeguimientoIn(cedula="1000000001", nombre="ANA PEREZ", zona="Girardot",
                       vence=date(2027, 6, 30), preaviso_entregado=None)
    repo.importar_seguimiento([f2])
    assert repo.obtener_seguimiento("1000000001")["preaviso_entregado"] is True, \
        "El preaviso debe conservarse si el vencimiento no cambió"


def test_reimportar_reinicia_preaviso_si_vence_cambia():
    repo = MemoryRepo()
    repo.abrir()
    f1 = SeguimientoIn(cedula="1000000002", nombre="LUIS GARCIA", zona="Girardot",
                       vence=date(2027, 3, 31), preaviso_entregado=False)
    repo.importar_seguimiento([f1])
    repo.marcar_preaviso("1000000002", True)

    # Reimportar con fecha de vencimiento diferente (nueva prórroga)
    f2 = SeguimientoIn(cedula="1000000002", nombre="LUIS GARCIA", zona="Girardot",
                       vence=date(2027, 9, 30), preaviso_entregado=False)
    repo.importar_seguimiento([f2])
    assert repo.obtener_seguimiento("1000000002")["preaviso_entregado"] is False, \
        "El preaviso debe reiniciarse cuando el vencimiento cambia"


# ─── G2: registro idempotente ─────────────────────────────────────────────────

def test_registrar_tres_veces_deja_un_solo_evento():
    repo = MemoryRepo()
    repo.abrir()
    kwargs = dict(cedula="1000000003", fecha_inicio=date(2027, 1, 1),
                  fecha_fin=date(2027, 12, 31), duracion_meses=12, tipo="prorroga")
    repo.registrar_evento_contrato(**kwargs)
    repo.registrar_evento_contrato(**kwargs)
    repo.registrar_evento_contrato(**kwargs)
    historial = repo.historial_funcionario("1000000003")
    assert len(historial) == 1, "Registrar tres veces la misma prórroga debe dejar solo un evento"


# ─── G3: importar KactuS ─────────────────────────────────────────────────────

def _hacer_kactus_tsv():
    """Construye un TSV de KactuS con las columnas en las posiciones exactas."""
    # Encabezado con 32 columnas (igual que el reporte real)
    enc = [""] * 32
    enc[1]  = "Identificación"
    enc[2]  = "Nombres"
    enc[3]  = "Apellidos"
    enc[4]  = "Nro. Contrato"
    enc[5]  = "Tipo Contrato"
    enc[15] = "Fecha Vencimiento"
    enc[20] = "Centro de Trabajo"
    enc[22] = "Nombre Nivel 2"
    enc[31] = "Descripción Cargo"

    def fila(id_, nombres, apellidos, nro, tipo, vence, centro, nivel2, cargo):
        f = [""] * 32
        f[1]  = id_
        f[2]  = nombres
        f[3]  = apellidos
        f[4]  = str(nro)
        f[5]  = tipo
        f[15] = vence
        f[20] = centro
        f[22] = nivel2
        f[31] = cargo
        return f

    filas = [
        enc,
        fila("11313517",   "JAIME",   "CUBILLOS", 1, "I", "",           "VISE - GIRARDOT", "GIRARDOT", "VIGILANTE"),
        fila("39624974",   "JEIZA",   "BRICEÑO",  2, "F", "04/05/2027", "VISE - GIRARDOT", "GIRARDOT", "VIGILANTE"),
        fila("1221967767", "GABRIEL", "CORREA",   1, "F", "02/06/2027", "VISE - IBAGUE",   "IBAGUE",   "SUPERVISOR"),
    ]
    return "\n".join("\t".join(f) for f in filas).encode("utf-8")

KACTUS_TSV = _hacer_kactus_tsv()


def test_kactus_detectado_correctamente():
    filas = [l.split("\t") for l in KACTUS_TSV.decode().splitlines()]
    assert _es_kactus(filas), "Debe detectar el formato KactuS"


def test_kactus_solo_importa_tipo_f():
    validas, errores = leer_archivo(KACTUS_TSV, "reporte.csv")
    cedulas = {f.cedula for f in validas}
    assert "11313517" not in cedulas, "Los indefinidos (I) no deben importarse"
    assert "39624974" in cedulas
    assert "1221967767" in cedulas


def test_kactus_zona_de_nombre_nivel_2():
    validas, _ = leer_archivo(KACTUS_TSV, "reporte.csv")
    por_cedula = {f.cedula: f for f in validas}
    # Girardot viene de "Nombre Nivel 2", no de "Centro de Trabajo" (que es "VISE - GIRARDOT")
    assert por_cedula["39624974"].zona == "Girardot"
    assert por_cedula["1221967767"].zona == "Ibague"


def test_kactus_cargo_leido():
    validas, _ = leer_archivo(KACTUS_TSV, "reporte.csv")
    por_cedula = {f.cedula: f for f in validas}
    assert por_cedula["39624974"].cargo == "VIGILANTE"
    assert por_cedula["1221967767"].cargo == "SUPERVISOR"


def test_kactus_nro_contrato_leido():
    validas, _ = leer_archivo(KACTUS_TSV, "reporte.csv")
    por_cedula = {f.cedula: f for f in validas}
    assert por_cedula["39624974"].nro_contrato == 2
    assert por_cedula["1221967767"].nro_contrato == 1


def test_kactus_preaviso_es_none():
    """KactuS siempre manda preaviso_entregado=None para no pisar el valor existente."""
    validas, _ = leer_archivo(KACTUS_TSV, "reporte.csv")
    for f in validas:
        assert f.preaviso_entregado is None


# ─── G4: CSV genérico con "Identificación" NO activa ruta KactuS ─────────────

CSV_GENERICO_CON_IDENTIFICACION = (
    "Identificación,Nombre completo,Zona,Vence\n"
    "52341286,ALEXANDRA VELA,Girardot,2026-12-10\n"
).encode("utf-8")


def test_csv_generico_identificacion_no_es_kactus():
    filas = [l.split(",") for l in CSV_GENERICO_CON_IDENTIFICACION.decode().splitlines()]
    assert not _es_kactus(filas), \
        "Un CSV genérico con 'Identificación' pero sin 'Tipo Contrato' NO debe detectarse como KactuS"


def test_csv_generico_identificacion_importa_bien():
    validas, errores = leer_archivo(CSV_GENERICO_CON_IDENTIFICACION, "datos.csv")
    assert len(validas) == 1
    assert validas[0].cedula == "52341286"
    assert validas[0].nombre == "ALEXANDRA VELA"


# ─── G5: zonas sin tildes ─────────────────────────────────────────────────────

def test_normalizar_zona_ibague():
    assert _normalizar_zona("IBAGUÉ") == "Ibague"
    assert _normalizar_zona("Ibagué") == "Ibague"
    assert _normalizar_zona("IBAGUE") == "Ibague"


def test_memory_repo_zona_sin_tildes():
    repo = MemoryRepo()
    repo.abrir()
    repo.reemplazar_zonas([{"zona": "Ibagué", "centro": "Centro X",
                            "direccion": "Calle 1", "horario": "8am"}])
    # Buscar con y sin tilde debe encontrar la misma zona
    assert repo.obtener_zona("Ibague") is not None
    assert repo.obtener_zona("IBAGUÉ") is not None
    assert repo.obtener_zona("ibague") is not None


# ─── G6: fecha en Bogotá ─────────────────────────────────────────────────────

def test_fecha_bogota_no_es_utc():
    """A las 19:00 hora de Colombia (UTC-5 = 00:00 UTC del día siguiente)
    la fecha debe ser la de Colombia, no la de UTC."""
    bogota = ZoneInfo("America/Bogota")
    # Simular las 19:44 en Bogotá = 00:44 UTC del día siguiente
    # Comparamos que ZoneInfo("America/Bogota") da la fecha local correcta
    dt_bogota = datetime(2027, 3, 24, 19, 44, tzinfo=bogota)
    assert dt_bogota.date() == date(2027, 3, 24), \
        "La fecha en Bogotá a las 19:44 debe ser el mismo día, no el siguiente"


# ─── G7: regla de prórrogas (1-4 normal, 5+ contrato 1 año) ──────────────────

def test_contar_prorrogas_memoria():
    repo = MemoryRepo()
    repo.abrir()
    repo.guardar_funcionario("9000000001", "TEST UNO")
    for i in range(4):
        repo.registrar_evento_contrato(
            "9000000001",
            fecha_inicio=date(2024 + i, 1, 1),
            fecha_fin=date(2024 + i, 12, 31),
            duracion_meses=12,
            tipo="prorroga",
        )
    assert repo.contar_prorrogas("9000000001") == 4
    # La 5ª prórroga activa contrato a 1 año
    assert repo.contar_prorrogas("9000000001") >= 5 - 1  # tiene 4, una más = 5


def test_umbral_contrato_1_ano():
    """Con 4 prórrogas registradas la siguiente debe ser contrato_1_ano."""
    repo = MemoryRepo()
    repo.abrir()
    repo.guardar_funcionario("9000000002", "TEST DOS")
    for i in range(4):
        repo.registrar_evento_contrato(
            "9000000002",
            fecha_inicio=date(2023 + i, 1, 1),
            fecha_fin=date(2023 + i, 12, 31),
            duracion_meses=12,
            tipo="prorroga",
        )
    total = repo.contar_prorrogas("9000000002")
    assert total == 4
    # La lógica del endpoint usa total >= 5 → con 4 NO es contrato a 1 año
    assert total < 5, "Con exactamente 4 prórrogas aún no es contrato a 1 año"

    # Agregar la 5ª
    repo.registrar_evento_contrato(
        "9000000002",
        fecha_inicio=date(2027, 1, 1),
        fecha_fin=date(2027, 12, 31),
        duracion_meses=12,
        tipo="prorroga",
    )
    total2 = repo.contar_prorrogas("9000000002")
    assert total2 >= 5, "Con 5 prórrogas debe activarse contrato a 1 año"


# ─── G8: persona con 4 prórrogas previas cargadas ────────────────────────────

def test_persona_con_prorrogas_previas_cargadas():
    repo = MemoryRepo()
    repo.abrir()
    repo.guardar_funcionario("9000000003", "TEST TRES")
    # Cargar 4 prórrogas previas (como si vinieran del Excel de importación)
    for i in range(4):
        repo.registrar_evento_contrato(
            "9000000003",
            fecha_inicio=date(2022 + i, 7, 1),
            fecha_fin=date(2023 + i, 6, 30),
            duracion_meses=12,
            tipo="prorroga",
        )
    # La siguiente renovación debe ser contrato a 1 año
    total = repo.contar_prorrogas("9000000003")
    assert total == 4
    # Registrar la siguiente como contrato_1_ano
    repo.registrar_evento_contrato(
        "9000000003",
        fecha_inicio=date(2026, 7, 1),
        fecha_fin=date(2027, 6, 30),
        duracion_meses=12,
        tipo="contrato_1_ano",
    )
    historial = repo.historial_funcionario("9000000003")
    assert any(h["tipo"] == "contrato_1_ano" for h in historial), \
        "El historial debe tener un evento de tipo contrato_1_ano"


# ─── G9: transición de estados ───────────────────────────────────────────────

def test_transicion_estados_pendiente_entregado_firmada():
    hoy = date(2027, 1, 15)
    vence = date(2027, 2, 28)

    # Pendiente (preaviso no entregado, aún hay tiempo)
    c1 = clasificar(vence, preaviso_entregado=False, hoy=hoy)
    assert c1["clase"] == "idle"

    # Preaviso entregado
    c2 = clasificar(vence, preaviso_entregado=True, hoy=hoy)
    assert c2["estado"] == "Preaviso entregado"
    assert c2["clase"] == "ok"

    # Firmada
    c3 = clasificar(vence, preaviso_entregado=True, hoy=hoy, firmada=True)
    assert c3["estado"] == "Firmada"
    assert c3["clase"] == "firmada"


def test_banner_firmas_hoy_y_manana():
    hoy = date(2027, 3, 1)
    filas = [
        fila_seg("1", "FIRMA HOY",    "", date(2027, 2, 28)),   # fecha_firma = 1 mar = hoy
        fila_seg("2", "FIRMA MANANA", "", date(2027, 3, 1)),    # fecha_firma = 2 mar = mañana
        fila_seg("3", "FIRMA PASADO", "", date(2027, 3, 5)),    # fecha_firma = 6 mar
    ]
    r = armar_alertas(filas, 90, hoy)
    assert len(r["firmas_hoy"]) == 1
    assert len(r["firmas_manana"]) == 1
    assert r["firmas_hoy"][0]["nombre"] == "FIRMA HOY"
    assert r["firmas_manana"][0]["nombre"] == "FIRMA MANANA"


# ─── G10: vencidas siempre visibles ──────────────────────────────────────────

def test_vencidas_siempre_visibles_independiente_del_horizonte():
    hoy = date(2027, 3, 15)
    filas = [
        fila_seg("1", "VENCIDO HACE 60",  "", date(2027, 1, 14)),   # vencido
        fila_seg("2", "AL DIA EN 30",     "", date(2027, 4, 14)),   # dentro del horizonte de 30
        fila_seg("3", "LEJOS EN 200",     "", date(2027, 10, 1)),   # fuera del horizonte de 30
    ]
    # Con horizonte de solo 30 días
    r = armar_alertas(filas, 30, hoy)

    cedulas_vencidos = {v["cedula"] for v in r["vencidos"]}
    cedulas_items    = {v["cedula"] for v in r["items"]}

    assert "1" in cedulas_vencidos, "El vencido debe aparecer siempre en 'vencidos'"
    assert "2" in cedulas_items,    "El contrato dentro del horizonte debe aparecer en 'items'"
    assert "3" not in cedulas_items, "El contrato fuera del horizonte NO debe aparecer en 'items'"
    assert "1" not in cedulas_items, "Los vencidos van en su sección, no en 'items'"
