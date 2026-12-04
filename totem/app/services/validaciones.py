"""Validaciones compartidas entre módulos.

Centralizarlas evita que cada formulario invente sus propias reglas y que
los mensajes de error cambien de una pantalla a otra.
"""

import re
from datetime import date

RE_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")


class ErrorValidacion(Exception):
    """Agrupa los errores de un formulario: {campo: mensaje}."""

    def __init__(self, errores: dict[str, str]):
        self.errores = errores
        super().__init__("; ".join(f"{k}: {v}" for k, v in errores.items()))


def validar_cedula(cedula: str) -> bool:
    """Diez dígitos. Nada más.

    Antes se comprobaba el dígito verificador módulo 10, el código de
    provincia y la regla del tercer dígito. Se quitó: rechazaba
    cédulas buenas y dejaba a gente real sin poder registrarse.

    El mostrador necesita poder anotar lo que dice el documento que
    tiene en la mano. Una validación que discute con el documento
    estorba más de lo que ayuda.
    """
    return bool(cedula) and cedula.isdigit() and len(cedula) == 10


def validar_correo(correo: str) -> bool:
    return bool(RE_CORREO.match(correo.strip()))


def validar_celular(celular: str) -> bool:
    """Celular ecuatoriano: 10 dígitos que empiezan en 09."""
    limpio = solo_digitos(celular)
    return len(limpio) == 10 and limpio.startswith("09")


def solo_digitos(texto: str) -> str:
    """Quita espacios, guiones y paréntesis de un número."""
    return re.sub(r"\D", "", texto or "")


def validar_fecha_nacimiento(fecha: date) -> str | None:
    """Devuelve el mensaje de error, o None si la fecha es razonable."""
    hoy = date.today()
    if fecha > hoy:
        return "La fecha de nacimiento no puede ser futura."
    if fecha.year < hoy.year - 120:
        return "Revise la fecha de nacimiento, parece equivocada."
    return None


def limpiar(valor: str | None) -> str | None:
    """Normaliza un campo opcional: espacios fuera, vacío se vuelve None."""
    if valor is None:
        return None
    valor = valor.strip()
    return valor or None
