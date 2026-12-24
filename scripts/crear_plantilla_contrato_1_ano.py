"""Crea la plantilla Word del contrato a 1 año con los marcadores {{...}} de VISE.
Ejecutar una sola vez:  python scripts/crear_plantilla_contrato_1_ano.py
"""
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pathlib import Path

OUT = Path(__file__).parent.parent / "app" / "templates" / "contrato_1_ano.docx"

doc = Document()

# Márgenes
for s in doc.sections:
    s.top_margin    = Cm(2.5)
    s.bottom_margin = Cm(2.5)
    s.left_margin   = Cm(3)
    s.right_margin  = Cm(2.5)

def titulo(text, size=14, bold=True, center=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.LEFT
    r = p.add_run(text)
    r.bold = bold
    r.font.size = Pt(size)
    return p

def campo(label, marcador, negrita_marcador=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r1 = p.add_run(f"{label}: ")
    r1.bold = True
    r1.font.size = Pt(11)
    r2 = p.add_run(marcador)
    r2.bold = negrita_marcador
    r2.font.size = Pt(11)
    return p

def parrafo(text, size=10, justify=True):
    p = doc.add_paragraph(text)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if justify else WD_ALIGN_PARAGRAPH.LEFT
    for r in p.runs:
        r.font.size = Pt(size)
    return p

# ── PÁGINA 1 ──────────────────────────────────────────────────────────────────
titulo("CONTRATO INDIVIDUAL DE TRABAJO TÉRMINO FIJO", 14)
titulo("INFERIOR A UN (1) AÑO", 12)
doc.add_paragraph()

# Tabla de encabezado (2 columnas)
tabla = doc.add_table(rows=0, cols=2)
tabla.style = "Table Grid"

def fila_tabla(col1_label, col1_val, col2_label, col2_val):
    row = tabla.add_row()
    for i, (lbl, val) in enumerate([(col1_label, col1_val), (col2_label, col2_val)]):
        cell = row.cells[i]
        p = cell.paragraphs[0]
        r1 = p.add_run(f"{lbl}:\n")
        r1.bold = True
        r1.font.size = Pt(10)
        r2 = p.add_run(val)
        r2.font.size = Pt(10)

fila_tabla("NOMBRE DEL EMPLEADOR", "VISE LTDA",
           "DOMICILIO DEL EMPLEADOR", "AV.30 NO. 7A - 41  B/ LA MAGDALENA")
fila_tabla("NOMBRE DEL TRABAJADOR", "{{NOMBRE}}",
           "DIRECCIÓN DEL TRABAJADOR", "{{DIRECCION_TRABAJADOR}}")
fila_tabla("CÉDULA DE CIUDADANÍA No.", "{{CEDULA}}",
           "CARGO", "{{CARGO}}")
fila_tabla("SALARIO BÁSICO", "{{SALARIO}}",
           "LUGAR Y FECHA DE NACIMIENTO", "{{FECHA_NACIMIENTO}}")
fila_tabla("PERÍODO DE PAGO", "QUINCENAL",
           "TÉRMINO DEL CONTRATO", "365 DÍAS")
fila_tabla("FECHA DE INICIO DE LABORES", "{{DIA_INICIO}} DE {{MES_INICIO}} {{ANIO_INICIO}}",
           "FECHA DE VENCIMIENTO DE CONTRATO", "{{DIA_VENC}} DE {{MES_VENC}} {{ANIO_VENC}}")
fila_tabla("LUGAR DONDE DESEMPEÑARÁ LAS LABORES", "CUALQUIER LUGAR DEL PAÍS",
           "CORREO ELECTRÓNICO", "{{CORREO_TRABAJADOR}}")

doc.add_paragraph()

# ── CLÁUSULAS (páginas 2-5, texto fijo) ──────────────────────────────────────
clausulas = [
    ("CLÁUSULA PRIMERA. OBJETO",
     "El empleador contrata los servicios personales del trabajador para desempeñar en forma exclusiva "
     "las funciones inherentes al cargo de {{CARGO}}, en ejecución del contrato de prestación de servicios "
     "de seguridad No {{NRO_CONTRATO_COMERCIAL}}, ({{CLIENTE_COMPLETO}}), para el cual es contratado."),

    ("CLÁUSULA SEGUNDA. OBLIGACIONES DEL TRABAJADOR",
     "Además de las obligaciones determinadas en la ley y en los reglamentos, el trabajador se compromete "
     "a cumplir con las siguientes obligaciones especiales: 1. A poner al servicio del empleador toda su "
     "capacidad de trabajo, en forma exclusiva en el desempeño de las funciones propias del oficio "
     "mencionado. 2. Custodiar y salvaguardar los bienes que le han sido confiados. 3. Guardar estricta "
     "reserva de todo cuanto llegue a su conocimiento por razón de su oficio. 4. Usar los equipos de "
     "comunicación asignados solo en beneficio de la empresa."),

    ("CLÁUSULA TERCERA. REMUNERACIÓN",
     "El empleador pagará al trabajador por la prestación de sus servicios el valor de {{SALARIO}}, "
     "pagadero de forma quincenal."),

    ("CLÁUSULA CUARTA. JORNADA DE TRABAJO",
     "El trabajador se obliga a laborar la jornada ordinaria máxima legal y en los turnos señalados por "
     "el empleador. Las partes acuerdan que el trabajador podrá laborar en jornadas laborales diarias de "
     "hasta doce (12) horas, sin que esto implique que se exceda la jornada máxima legal."),

    ("CLÁUSULA QUINTA. TÉRMINO DEL CONTRATO, PREAVISO Y PERÍODO DE PRUEBA",
     "El término de duración del contrato será de 365 días, con inicio el {{DIA_INICIO}} de {{MES_INICIO}} "
     "de {{ANIO_INICIO}} y vencimiento el {{DIA_VENC}} de {{MES_VENC}} de {{ANIO_VENC}}. "
     "Si antes de la fecha de vencimiento ninguna de las partes avisare por escrito su determinación de "
     "no prorrogar el contrato, con una antelación no inferior a treinta (30) días, este se entenderá "
     "prorrogado por períodos iguales."),

    ("CLÁUSULA SEXTA. TERMINACIÓN DEL CONTRATO",
     "Además del vencimiento del plazo fijo pactado, son justas causas para dar por terminado "
     "unilateralmente este contrato las enumeradas en los artículos 62 y 63 del C.S.T., modificados "
     "por el artículo 7° del Decreto 2351 de 1965."),
]

for titulo_clausula, texto in clausulas:
    p = doc.add_paragraph()
    r = p.add_run(titulo_clausula + ": ")
    r.bold = True
    r.font.size = Pt(10)
    r2 = p.add_run(texto)
    r2.font.size = Pt(10)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

doc.add_paragraph()
parrafo(
    "CLÁUSULA DÉCIMA SEXTA. SUJECIÓN A LA LEY Y A LA BUENA FE: Este contrato ha sido redactado "
    "estrictamente de acuerdo a la ley. EL TRABAJADOR manifiesta que ha leído el presente contrato, "
    "lo entiende y está de acuerdo íntegramente con el mismo.",
    size=10
)

# ── PÁGINA 6 — FIRMA ──────────────────────────────────────────────────────────
doc.add_page_break()

p_fecha = doc.add_paragraph()
p_fecha.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p_fecha.add_run(
    "Para constancia de lo expuesto y señal de compromiso, "
    "(se firma a los {{DIA_FIRMA}} días del mes de {{MES_FIRMA}} de {{ANIO_FIRMA}}.)"
)
r.font.size = Pt(11)

doc.add_paragraph()
doc.add_paragraph("HUELLA ÍNDICE DERECHO")
doc.add_paragraph()

# Tabla de firmas
t_firmas = doc.add_table(rows=4, cols=2)
celdas = [
    ("", ""),
    ("____________________________________", "_______________________________"),
    ("VISE LTDA", f"{{{{NOMBRE}}}}"),
    ("NIT. 860507033", f"C.C. {{{{CEDULA}}}}"),
]
for i, (c1, c2) in enumerate(celdas):
    row = t_firmas.rows[i]
    row.cells[0].text = c1
    row.cells[1].text = c2
    for cell in row.cells:
        for p in cell.paragraphs:
            for r in p.runs:
                r.font.size = Pt(11)

doc.add_paragraph()
p_testigo = doc.add_paragraph()
p_testigo.add_run("TESTIGO").bold = True
doc.add_paragraph()
doc.add_paragraph("_____________________________________")
doc.add_paragraph("C.C.")

doc.save(OUT)
print(f"Plantilla creada: {OUT}")
