"""Validación de lo que llega a la API."""
import re
from datetime import date, timedelta

from pydantic import BaseModel, Field, field_validator, model_validator

from .config import CIUDAD_DEFECTO, PREAVISO_DIAS
from .docs import calcular_fechas


def _solo_digitos(v: str) -> str:
    d = re.sub(r"\D", "", v or "")
    if not d:
        raise ValueError("La cédula debe tener números")
    return d


def _nombre(v: str) -> str:
    v = re.sub(r"\s+", " ", (v or "").strip()).upper()
    if not v:
        raise ValueError("El nombre no puede estar vacío")
    return v


class ZonaIn(BaseModel):
    zona: str
    centro: str = ""
    direccion: str = ""
    horario: str = ""

    @field_validator("zona", "centro", "direccion", "horario")
    @classmethod
    def _limpiar(cls, v: str) -> str:
        return (v or "").strip()


class ClienteIn(BaseModel):
    nombre_corto: str
    nombre_completo: str = ""
    nro_contrato: str = ""
    direccion: str = ""
    ciudad: str = ""

    @field_validator("nombre_corto", "nombre_completo", "nro_contrato", "direccion", "ciudad")
    @classmethod
    def _limpiar(cls, v: str) -> str:
        return (v or "").strip()


class SeguimientoIn(BaseModel):
    nombre: str
    cedula: str
    zona: str = ""
    vence: date
    preaviso_entregado: bool | None = False   # None = "no tocar" (importación KactuS)
    cargo: str = ""
    nro_contrato: int | None = None
    ingreso: date | None = None
    duracion_contrato: int | None = None

    @field_validator("nombre")
    @classmethod
    def _v_nombre(cls, v: str) -> str:
        return _nombre(v)

    @field_validator("cedula")
    @classmethod
    def _v_cedula(cls, v: str) -> str:
        return _solo_digitos(v)


class PreavisoIn(BaseModel):
    entregado: bool


class DocumentoIn(BaseModel):
    nombre: str
    cedula: str
    num_contrato: str = ""
    ciudad: str = CIUDAD_DEFECTO
    zona: str
    meses: int = Field(ge=1, le=60)
    fecha_contrato: date | None = None
    vence_actual: date | None = None
    # Campos nuevos para contrato a 1 año
    cliente_id: int | None = None          # FK a clientes
    direccion_trabajador: str = ""
    correo_trabajador: str = ""
    salario: str = ""
    fecha_nacimiento: date | None = None
    lugar_nacimiento: str = ""
    cargo: str = ""
    # Si no vienen, se calculan a partir de vence_actual y meses
    inicio: date | None = None
    nuevo_vencimiento: date | None = None
    fecha_preaviso: date | None = None
    fecha_firma: date | None = None
    registrar: bool = True

    @field_validator("nombre")
    @classmethod
    def _v_nombre(cls, v: str) -> str:
        return _nombre(v)

    @field_validator("cedula")
    @classmethod
    def _v_cedula(cls, v: str) -> str:
        return _solo_digitos(v)

    @field_validator("ciudad")
    @classmethod
    def _ciudad(cls, v: str) -> str:
        return (v or "").strip() or CIUDAD_DEFECTO

    @model_validator(mode="after")
    def _completar_fechas(self):
        if self.vence_actual is None and (self.inicio is None or self.nuevo_vencimiento is None):
            raise ValueError("Falta vence_actual (o inicio y nuevo_vencimiento)")
        if self.vence_actual is not None:
            calc = calcular_fechas(self.vence_actual, self.meses, PREAVISO_DIAS)
            for campo, valor in calc.items():
                if getattr(self, campo) is None:
                    setattr(self, campo, valor)
        else:
            if self.fecha_preaviso is None:
                self.fecha_preaviso = self.nuevo_vencimiento - timedelta(days=PREAVISO_DIAS)
            if self.fecha_firma is None:
                self.fecha_firma = self.inicio
        return self
