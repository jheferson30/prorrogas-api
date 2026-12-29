"""API local de prórrogas (Starlette). Arranque: python run.py"""
from __future__ import annotations

import json
import re
import unicodedata
from contextlib import asynccontextmanager
from datetime import date
from urllib.parse import quote
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import docs
from .alertas import armar_alertas
from .config import BACKEND, DATABASE_URL, PREAVISO_DIAS, STATIC_DIR
from .importar import leer_archivo
from .repo import crear_repo
from .schemas import ClienteIn, DocumentoIn, PreavisoIn, SeguimientoIn, ZonaIn

_BOGOTA = ZoneInfo("America/Bogota")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _hoy() -> date:
    """Fecha actual en la zona horaria de Colombia (no UTC)."""
    from datetime import datetime
    return datetime.now(_BOGOTA).date()


def _sin_tildes(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower().strip()


class _Json(JSONResponse):
    """JSON que sabe escribir fechas."""

    def render(self, content) -> bytes:
        return json.dumps(content, ensure_ascii=False, default=lambda o: o.isoformat()).encode("utf-8")


def _errores(e: ValidationError) -> str:
    partes = []
    for err in e.errors():
        campo = ".".join(str(x) for x in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        partes.append(f"{campo}: {msg}" if campo else msg)
    return "; ".join(partes)


async def _leer(request: Request, modelo: type[BaseModel] | None, *, lista: bool = False):
    ct = request.headers.get("content-type", "")
    if "application/json" not in ct:
        raise HTTPException(415, "Content-Type debe ser application/json")
    try:
        crudo = await request.json()
    except Exception:
        raise HTTPException(400, "El cuerpo debe ser JSON válido")
    try:
        if lista:
            if not isinstance(crudo, list):
                raise HTTPException(422, "Se esperaba una lista")
            return [modelo.model_validate(x) for x in crudo]
        return modelo.model_validate(crudo)
    except ValidationError as e:
        raise HTTPException(422, _errores(e))


def _repo(request: Request):
    return request.app.state.repo


def _cd(nombre: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode() or "documento"
    return f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nombre)}"


# ---------------- rutas ----------------
async def salud(request: Request):
    repo = _repo(request)
    await run_in_threadpool(repo.ping)
    return _Json({"ok": True, "backend": repo.nombre, "preaviso_dias": PREAVISO_DIAS})


async def zonas_listar(request: Request):
    return _Json(await run_in_threadpool(_repo(request).listar_zonas))


async def zonas_reemplazar(request: Request):
    zonas = await _leer(request, ZonaIn, lista=True)
    vistos, limpias = set(), []
    for z in zonas:
        if z.zona and z.zona.lower() not in vistos:   # sin vacías ni repetidas
            vistos.add(z.zona.lower())
            limpias.append(z.model_dump())
    if not limpias:
        raise HTTPException(422, "Debe quedar al menos una zona")
    await run_in_threadpool(_repo(request).reemplazar_zonas, limpias)
    return _Json(limpias)


async def seguimiento_listar(request: Request):
    return _Json(await run_in_threadpool(_repo(request).listar_seguimiento))


async def seguimiento_guardar(request: Request):
    d = await _leer(request, SeguimientoIn)
    repo = _repo(request)
    # Conservar cargo, nro_contrato e ingreso si el formulario los manda vacíos
    previo = await run_in_threadpool(repo.obtener_seguimiento, re.sub(r"\D", "", d.cedula))
    cargo      = d.cargo       or (previo.get("cargo")       if previo else "") or ""
    nro        = d.nro_contrato if d.nro_contrato is not None else (previo.get("nro_contrato") if previo else None)
    ingreso    = d.ingreso      or (previo.get("ingreso")     if previo else None)
    fila = await run_in_threadpool(
        repo.guardar_seguimiento,
        d.cedula, d.nombre, d.zona, d.vence, d.preaviso_entregado,
        cargo, nro, ingreso
    )
    return _Json(fila, status_code=201)


async def seguimiento_importar(request: Request):
    """Carga masiva de contratos: el cuerpo es el archivo (.xlsx o .csv) tal cual,
    y el nombre va en el parámetro ?archivo= para saber cómo abrirlo."""
    nombre = request.query_params.get("archivo", "")
    data = await request.body()
    if not data:
        raise HTTPException(400, "Adjunta el archivo de la base (cuerpo vacío)")
    if len(data) > 10 * 1024 * 1024:   # 10 MB
        raise HTTPException(413, "El archivo supera el límite de 10 MB")
    filas, errores = await run_in_threadpool(leer_archivo, data, nombre)
    if not filas:
        detalle = "; ".join(f"fila {e['fila']}: {e['detalle']}" for e in errores[:5]) or "no encontré filas"
        raise HTTPException(422, f"Ninguna fila se pudo importar ({detalle})")
    repo = _repo(request)
    await run_in_threadpool(repo.importar_seguimiento, filas)
    # Bloque C: sincronizar funcionarios
    await run_in_threadpool(repo.importar_funcionarios, filas)
    zonas_bd = await run_in_threadpool(repo.listar_zonas)
    registradas = {_sin_tildes(z["zona"]) for z in zonas_bd}
    desconocidas = sorted({f.zona for f in filas if f.zona and _sin_tildes(f.zona) not in registradas})
    return _Json({"importadas": len(filas), "errores": errores, "zonas_no_registradas": desconocidas})


async def seguimiento_preaviso(request: Request):
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    d = await _leer(request, PreavisoIn)
    fila = await run_in_threadpool(_repo(request).marcar_preaviso, cedula, d.entregado)
    if fila is None:
        raise HTTPException(404, "Ese contrato no está en seguimiento")
    return _Json(fila)


async def seguimiento_firmada(request: Request):
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    d = await _leer(request, PreavisoIn)   # reutiliza {entregado: bool}
    fila = await run_in_threadpool(_repo(request).marcar_firmada, cedula, d.entregado)
    if fila is None:
        raise HTTPException(404, "Ese contrato no está en seguimiento")
    return _Json(fila)


async def seguimiento_borrar(request: Request):
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    if not await run_in_threadpool(_repo(request).borrar_seguimiento, cedula):
        raise HTTPException(404, "Ese contrato no está en seguimiento")
    return Response(status_code=204)


async def alertas(request: Request):
    try:
        dias = int(request.query_params.get("dias", "90"))
        hoy = date.fromisoformat(request.query_params["hoy"]) if "hoy" in request.query_params else _hoy()
    except ValueError:
        raise HTTPException(422, "Parámetros inválidos: dias (entero) y hoy (AAAA-MM-DD)")
    filas = await run_in_threadpool(_repo(request).listar_seguimiento)
    return _Json(armar_alertas(filas, dias, hoy))


async def documentos(request: Request):
    clave = request.path_params["clave"]
    if clave != "zip" and clave not in docs.DOCUMENTOS:
        raise HTTPException(404, "Documento desconocido")
    d = await _leer(request, DocumentoIn)
    repo = _repo(request)

    zona = await run_in_threadpool(repo.obtener_zona, d.zona) if d.zona else {"zona":"","centro":"","direccion":"","horario":""}
    if d.zona and zona is None:
        raise HTTPException(422, f"La zona '{d.zona}' no existe. Agrégala en Zonas y centros médicos.")

    # Buscar cliente si viene cliente_id
    cliente = None
    if d.cliente_id:
        clientes = await run_in_threadpool(repo.listar_clientes)
        cliente = next((c for c in clientes if c["id"] == d.cliente_id), None)

    # Si no vino número de contrato en el formulario, buscarlo en seguimiento
    num_contrato = d.num_contrato.strip()
    seguimiento_previo = None
    if not num_contrato or d.registrar:
        seguimiento_previo = await run_in_threadpool(repo.obtener_seguimiento, re.sub(r"\D", "", d.cedula))
        if not num_contrato and seguimiento_previo and seguimiento_previo.get("nro_contrato"):
            num_contrato = str(seguimiento_previo["nro_contrato"])

    # --- Bloque D: regla art. 46 CST ---
    # Eventos 0-4: prórrogas normales. Evento 5: contrato a 1 año. Máximo 5.
    total_prorrogas = await run_in_threadpool(repo.contar_prorrogas, re.sub(r"\D", "", d.cedula))
    es_contrato_1_ano = total_prorrogas >= 5

    if es_contrato_1_ano:
        # Solo forzar contrato_1_ano si no se pidió explícitamente el preaviso
        if clave == "zip":
            clave = "zip_1_ano"
        elif clave != "preaviso":
            clave = "contrato_1_ano"
        if d.meses != 12:
            raise HTTPException(422, "Prórroga 4 en adelante: la duración debe ser 12 meses (contrato a 1 año)")
        tipo_evento = "contrato_1_ano"
    else:
        tipo_evento = "prorroga"

    # Generar con los documentos normales (contrato_1_ano usará su propia plantilla cuando exista)
    clave_doc = "zip" if clave in ("zip", "zip_1_ano") else clave
    # Si no existe plantilla de contrato_1_ano aún, usar renov como fallback
    if clave_doc not in docs.DOCUMENTOS and clave_doc != "zip":
        clave_doc = "renov"

    valores = docs.construir_valores(
        nombre=d.nombre, cedula=d.cedula, num_contrato=num_contrato, ciudad=d.ciudad,
        zona=zona, meses=d.meses, fecha_contrato=d.fecha_contrato, inicio=d.inicio,
        nuevo_vencimiento=d.nuevo_vencimiento, fecha_preaviso=d.fecha_preaviso,
        fecha_firma=d.fecha_firma,
        fecha_ingreso=seguimiento_previo.get("ingreso") if seguimiento_previo else None,
        cliente=cliente,
        cargo=seguimiento_previo.get("cargo", "") if seguimiento_previo else "",
        direccion_trabajador=d.direccion_trabajador,
        correo_trabajador=d.correo_trabajador,
        salario=d.salario,
        fecha_nacimiento=d.fecha_nacimiento,
        lugar_nacimiento=d.lugar_nacimiento,
    )
    if clave_doc == "zip":
        if es_contrato_1_ano:
            contenido = docs.generar_zip_1_ano(valores, d.nombre)
        else:
            contenido = docs.generar_zip(valores, d.nombre)
        tipo = "application/zip"
        nombre = f"{'Contrato 1 ano' if es_contrato_1_ano else 'Prorroga'} - {docs.nombre_seguro(d.nombre)}.zip"
    else:
        contenido = docs.rellenar(clave_doc, valores)
        tipo = DOCX
        nombre = docs.nombre_archivo(clave_doc, d.nombre)

    if d.registrar:
        cargo_previo    = d.cargo or (seguimiento_previo.get("cargo", "") if seguimiento_previo else "") or ""
        ingreso_previo  = seguimiento_previo.get("ingreso") if seguimiento_previo else None
        nro_prev        = seguimiento_previo.get("nro_contrato") if seguimiento_previo else None
        # Datos extra: usar los del formulario; si vienen vacíos, conservar lo que ya había en funcionarios
        func_previo = await run_in_threadpool(repo.obtener_funcionario, re.sub(r"\D", "", d.cedula))
        def _prev(campo, nuevo):
            return nuevo or (func_previo.get(campo, "") if func_previo else "") or ""
        def _prev_date(campo, nuevo):
            return nuevo or (func_previo.get(campo) if func_previo else None)
        dir_trab   = _prev("direccion",        d.direccion_trabajador)
        correo_trab= _prev("correo",           d.correo_trabajador)
        salario_   = _prev("salario",          d.salario)
        fnac_      = _prev_date("fecha_nacimiento", d.fecha_nacimiento)
        lnac_      = _prev("lugar_nacimiento", d.lugar_nacimiento)
        # Registrar evento primero — si ya existía (descarga duplicada) devuelve None
        evento_insertado = await run_in_threadpool(
            repo.registrar_evento_contrato,
            d.cedula, d.inicio, d.nuevo_vencimiento, d.meses, tipo_evento, nro_prev
        )
        # Solo subir el número de contrato si el evento realmente se insertó
        nuevo_nro = (nro_prev + 1) if (nro_prev and evento_insertado) else nro_prev
        # NO actualizar seguimiento.vence aquí — el vencimiento se actualiza cuando
        # el usuario marque "Cláusula firmada". El nuevo vence queda en contratos_prorrogas.
        # Solo actualizar cargo/nro si es primera descarga para no perder datos.
        if evento_insertado and nro_prev is not None:
            seg_act = await run_in_threadpool(repo.obtener_seguimiento, re.sub(r"\D", "", d.cedula))
            if seg_act:
                await run_in_threadpool(
                    repo.guardar_seguimiento,
                    d.cedula, d.nombre, zona["zona"], seg_act["vence"],
                    seg_act.get("preaviso_entregado", False),
                    cargo_previo, nuevo_nro, ingreso_previo
                )
        await run_in_threadpool(
            lambda: repo.registrar_historial(
                cedula=d.cedula, nombre=d.nombre, zona=zona["zona"], meses=d.meses, inicio=d.inicio,
                nuevo_vencimiento=d.nuevo_vencimiento, fecha_preaviso=d.fecha_preaviso,
            )
        )
        await run_in_threadpool(
            repo.guardar_funcionario,
            d.cedula, d.nombre, cargo_previo, zona["zona"], ingreso_previo,
            "F", True,
            dir_trab, correo_trab, salario_, fnac_, lnac_
        )
    return Response(contenido, media_type=tipo, headers={"Content-Disposition": _cd(nombre)})


async def numero_prorrogas(request: Request):
    """Devuelve cuántas prórrogas tiene un funcionario y qué tipo de documento le corresponde."""
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    total = await run_in_threadpool(_repo(request).contar_prorrogas, cedula)
    return _Json({
        "cedula": cedula,
        "total_prorrogas": total,
        "siguiente_es_contrato_1_ano": total >= 5,
        "mensaje": "Prórroga 5: se genera contrato a 1 año (duración fija 12 meses)" if total >= 5 else None,
    })


async def inicio(request: Request):
    return FileResponse(STATIC_DIR / "index.html")


# --- funcionarios (Bloque C) ---
async def funcionarios_listar(request: Request):
    solo_activos = request.query_params.get("activos", "true").lower() != "false"
    repo = _repo(request)
    funcs = await run_in_threadpool(repo.listar_funcionarios, solo_activos)
    # Cruzar con seguimiento para agregar vence y nro_contrato
    segs = {s["cedula"]: s for s in await run_in_threadpool(repo.listar_seguimiento)}
    resultado = []
    for f in funcs:
        seg = segs.get(f["cedula"], {})
        resultado.append({
            **f,
            "vence":        seg.get("vence"),
            "nro_contrato": seg.get("nro_contrato") or f.get("nro_contrato"),
        })
    return _Json(resultado)


async def funcionario_actualizar(request: Request):
    """Edición inline desde la tabla de Base de datos."""
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    repo = _repo(request)
    ct = request.headers.get("content-type", "")
    if "application/json" not in ct:
        raise HTTPException(415, "Content-Type debe ser application/json")
    try:
        datos = await request.json()
    except Exception:
        raise HTTPException(400, "El cuerpo debe ser JSON válido")

    # Actualizar funcionarios
    campos_func = ("nombre", "cargo", "zona", "fecha_ingreso")
    func = await run_in_threadpool(repo.obtener_funcionario, cedula)
    if func is None:
        raise HTTPException(404, "Funcionario no encontrado")
    nuevo_nombre        = str(datos.get("nombre", func["nombre"])).strip().upper() or func["nombre"]
    nuevo_cargo         = str(datos.get("cargo",  func["cargo"]  or "")).strip()
    nueva_zona          = str(datos.get("zona",   func["zona"]   or "")).strip()
    nuevo_ingreso       = datos.get("fecha_ingreso") or func.get("fecha_ingreso")
    nueva_direccion     = str(datos.get("direccion",        func.get("direccion","")        or "")).strip()
    nuevo_correo        = str(datos.get("correo",           func.get("correo","")           or "")).strip()
    nuevo_salario       = str(datos.get("salario",          func.get("salario","")          or "")).strip()
    nueva_fnac          = datos.get("fecha_nacimiento")     or func.get("fecha_nacimiento")
    nuevo_lugar_nac     = str(datos.get("lugar_nacimiento", func.get("lugar_nacimiento","") or "")).strip().upper()
    nueva_duracion      = datos.get("duracion_contrato")    or func.get("duracion_contrato")
    if nueva_duracion is not None:
        try: nueva_duracion = int(nueva_duracion)
        except: nueva_duracion = func.get("duracion_contrato")
    await run_in_threadpool(
        repo.guardar_funcionario,
        cedula, nuevo_nombre, nuevo_cargo, nueva_zona, nuevo_ingreso,
        "F", func.get("activo", True),
        nueva_direccion, nuevo_correo, nuevo_salario, nueva_fnac, nuevo_lugar_nac,
        nueva_duracion
    )

    # Actualizar seguimiento si viene vence o nro_contrato
    seg = await run_in_threadpool(repo.obtener_seguimiento, cedula)
    if seg and ("vence" in datos or "nro_contrato" in datos):
        nuevo_vence = datos.get("vence") or str(seg["vence"])
        nuevo_nro   = datos.get("nro_contrato")
        if nuevo_nro is not None:
            try:
                nuevo_nro = int(str(nuevo_nro).strip()) if str(nuevo_nro).strip() else None
            except ValueError:
                nuevo_nro = seg.get("nro_contrato")
        else:
            nuevo_nro = seg.get("nro_contrato")
        from datetime import date as _date
        try:
            vence_date = _date.fromisoformat(str(nuevo_vence))
        except Exception:
            vence_date = seg["vence"]
        await run_in_threadpool(
            repo.guardar_seguimiento,
            cedula, seg["nombre"], seg["zona"], vence_date,
            seg["preaviso_entregado"], seg.get("cargo",""), nuevo_nro, seg.get("ingreso")
        )
    # Actualizar número de prórrogas previas si viene el campo
    if "prorrogas_previas" in datos:
        try:
            nuevas = int(datos["prorrogas_previas"])
        except (TypeError, ValueError):
            raise HTTPException(422, "prorrogas_previas debe ser un número entero")
        if nuevas < 0 or nuevas > 10:
            raise HTTPException(422, "prorrogas_previas debe estar entre 0 y 10")
        actuales = await run_in_threadpool(repo.contar_prorrogas, cedula)
        if nuevas != actuales:
            await run_in_threadpool(repo.ajustar_prorrogas_previas, cedula, nuevas)
    func2 = await run_in_threadpool(repo.obtener_funcionario, cedula)
    seg2  = await run_in_threadpool(repo.obtener_seguimiento, cedula) or {}
    total = await run_in_threadpool(repo.contar_prorrogas, cedula)
    return _Json({**func2, "vence": seg2.get("vence"), "nro_contrato": seg2.get("nro_contrato"),
                  "total_prorrogas": total})


async def funcionario_ficha(request: Request):
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    repo = _repo(request)
    func = await run_in_threadpool(repo.obtener_funcionario, cedula)
    if func is None:
        raise HTTPException(404, "Funcionario no encontrado")
    historial = await run_in_threadpool(repo.historial_funcionario, cedula)
    total_prorrogas = await run_in_threadpool(repo.contar_prorrogas, cedula)
    return _Json({**func, "historial": historial, "total_prorrogas": total_prorrogas})


async def funcionario_inactivar(request: Request):
    cedula = re.sub(r"\D", "", request.path_params["cedula"])
    if not await run_in_threadpool(_repo(request).marcar_inactivo, cedula):
        raise HTTPException(404, "Funcionario no encontrado")
    return Response(status_code=204)


# --- clientes (Bloque F) ---
async def clientes_listar(request: Request):
    return _Json(await run_in_threadpool(_repo(request).listar_clientes))


async def clientes_reemplazar(request: Request):
    clientes = await _leer(request, ClienteIn, lista=True)
    limpios = [c.model_dump() for c in clientes if c.nombre_corto.strip()]
    if not limpios:
        raise HTTPException(422, "Debe quedar al menos un cliente")
    await run_in_threadpool(_repo(request).reemplazar_clientes, limpios)
    return _Json(limpios)


async def _http_error(request: Request, exc: HTTPException):
    return _Json({"detail": exc.detail}, status_code=exc.status_code)


async def _error_inesperado(request: Request, exc: Exception):
    return _Json({"detail": f"Error del servidor: {type(exc).__name__}. Revisa la consola donde corre la API."},
                 status_code=500)


def crear_app(repo=None) -> Starlette:
    repo = repo or crear_repo(BACKEND, DATABASE_URL)

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(repo.abrir)
        app.state.repo = repo
        yield
        await run_in_threadpool(repo.cerrar)

    rutas = [
        Route("/", inicio),
        Route("/api/salud", salud),
        Route("/api/zonas", zonas_listar, methods=["GET"]),
        Route("/api/zonas", zonas_reemplazar, methods=["PUT"]),
        Route("/api/seguimiento", seguimiento_listar, methods=["GET"]),
        Route("/api/seguimiento", seguimiento_guardar, methods=["POST"]),
        Route("/api/seguimiento/importar", seguimiento_importar, methods=["POST"]),
        Route("/api/seguimiento/{cedula}/preaviso", seguimiento_preaviso, methods=["PATCH"]),
        Route("/api/seguimiento/{cedula}/firmada", seguimiento_firmada, methods=["PATCH"]),
        Route("/api/seguimiento/{cedula}", seguimiento_borrar, methods=["DELETE"]),
        Route("/api/alertas", alertas),
        Route("/api/documentos/{clave}", documentos, methods=["POST"]),
        Route("/api/prorrogas/numero/{cedula}", numero_prorrogas, methods=["GET"]),
        Route("/api/funcionarios", funcionarios_listar, methods=["GET"]),
        Route("/api/funcionarios/{cedula}", funcionario_ficha, methods=["GET"]),
        Route("/api/funcionarios/{cedula}", funcionario_actualizar, methods=["PATCH"]),
        Route("/api/funcionarios/{cedula}/inactivar", funcionario_inactivar, methods=["POST"]),
        Route("/api/clientes", clientes_listar, methods=["GET"]),
        Route("/api/clientes", clientes_reemplazar, methods=["PUT"]),
        Mount("/static", StaticFiles(directory=STATIC_DIR), name="static"),
    ]
    app = Starlette(
        routes=rutas,
        lifespan=lifespan,
        exception_handlers={HTTPException: _http_error, Exception: _error_inesperado},
        middleware=[
            Middleware(
                TrustedHostMiddleware,
                allowed_hosts=["localhost", "127.0.0.1", "::1",
                                "localhost:8000", "127.0.0.1:8000", "::1:8000"],
            ),
        ],
    )
    app.state.repo = repo
    return app

