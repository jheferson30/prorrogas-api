"""Pruebas de la lógica (no necesitan base de datos):  python -m pytest -q"""
import io
import re
import zipfile
from datetime import date

from app import docs
from app.alertas import armar_alertas, clasificar


def test_fin_de_prorroga_ejemplo_del_usuario():
    # prórroga desde el 29-oct-2026 por 6 meses vence el 28-abr-2027
    assert docs.fin_de_prorroga(date(2026, 10, 29), 6) == date(2027, 4, 28)


def test_fin_de_prorroga_dia_31():
    assert docs.fin_de_prorroga(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert docs.fin_de_prorroga(date(2027, 1, 1), 3) == date(2027, 3, 31)


def test_calcular_fechas():
    f = docs.calcular_fechas(date(2026, 10, 28), 6, 35)
    assert f["inicio"] == date(2026, 10, 29)
    assert f["nuevo_vencimiento"] == date(2027, 4, 28)
    assert f["fecha_preaviso"] == date(2027, 3, 24)
    assert f["fecha_firma"] == date(2026, 10, 29)


def test_texto_y_cedula():
    assert docs.fecha_texto(date(2027, 4, 28)) == "28 de Abril de 2027"
    assert docs.formatear_cedula("1109491159") == "1.109.491.159"
    assert docs.formatear_cedula("1.109.491.159") == "1.109.491.159"


def _valores(**extra):
    base = dict(
        nombre="JUAN PÉREZ & HIJOS <X>", cedula="1000000001", num_contrato="", ciudad="Girardot",
        zona={"centro": "AIS OCUPACIONAL", "direccion": "CRA 8 NO. 19-32", "horario": "SOLICITAR CITA"},
        meses=6, fecha_contrato=None, inicio=date(2026, 10, 29), nuevo_vencimiento=date(2027, 4, 28),
        fecha_preaviso=date(2027, 3, 24), fecha_firma=date(2026, 10, 29),
    )
    base.update(extra)
    return docs.construir_valores(**base)


def _xml(datos: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(datos)).read("word/document.xml").decode("utf-8")


def test_documentos_sin_marcadores_y_con_datos():
    v = _valores()
    for clave in docs.DOCUMENTOS:
        xml = _xml(docs.rellenar(clave, v))
        assert not re.search(r"\{\{\w+\}\}", xml), clave
        assert "JUAN PÉREZ &amp; HIJOS &lt;X&gt;" in xml, clave   # se escapa el XML
    assert "28 de Abril de 2027" in _xml(docs.rellenar("preaviso", v))
    assert "AIS OCUPACIONAL" in _xml(docs.rellenar("preaviso", v))
    assert "6 meses" in _xml(docs.rellenar("renov", v))


def test_campos_opcionales_quedan_en_blanco():
    xml = _xml(docs.rellenar("renov", _valores()))
    assert "________" in xml            # número de contrato
    xml = _xml(docs.rellenar("trabajador", _valores()))
    assert "___" in xml                 # fecha del contrato original


def test_zip_con_los_tres():
    z = zipfile.ZipFile(io.BytesIO(docs.generar_zip(_valores(), "JUAN PÉREZ")))
    assert len(z.namelist()) == 3
    assert all(n.endswith(".docx") for n in z.namelist())


def test_clasificar_estados():
    hoy = date(2026, 12, 16)
    assert clasificar(date(2026, 12, 10), False, hoy)["clase"] == "bad"
    assert clasificar(date(2027, 1, 10), False, hoy)["estado"] == "Preaviso pendiente"
    assert clasificar(date(2027, 1, 20), False, hoy)["estado"] == "Entregar preaviso hoy"
    assert clasificar(date(2027, 1, 5), True, hoy)["clase"] == "ok"
    assert clasificar(date(2027, 2, 10), False, hoy)["clase"] == "idle"
    c = clasificar(date(2027, 2, 10), False, hoy)
    assert c["fecha_preaviso"] == date(2027, 1, 6) and c["fecha_firma"] == date(2027, 2, 11)


def test_armar_alertas():
    hoy = date(2026, 12, 16)
    filas = [
        dict(cedula="1", nombre="A", zona="", vence=date(2026, 12, 10), preaviso_entregado=False, firmada=False),
        dict(cedula="2", nombre="B", zona="", vence=date(2027, 1, 10),  preaviso_entregado=False, firmada=False),
        dict(cedula="3", nombre="C", zona="", vence=date(2026, 12, 30), preaviso_entregado=True,  firmada=False),
        dict(cedula="4", nombre="D", zona="", vence=date(2027, 9, 30),  preaviso_entregado=False, firmada=False),
    ]
    r = armar_alertas(filas, 90, hoy)
    assert r["resumen"] == {"preaviso_por_entregar": 1, "firmas_en_15_dias": 1, "vencidos": 1}
    # A está en vencidos (separado), C y B en items
    assert [x["nombre"] for x in r["vencidos"]] == ["A"]
    assert [x["nombre"] for x in r["items"]]    == ["C", "B"]
    assert r["mas_adelante"] == 1
