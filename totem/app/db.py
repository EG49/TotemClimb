"""Acceso a PostgreSQL mediante un pool de conexiones.

Esta es la única pieza del sistema que sabe cómo se habla con la base de
datos. Los repositorios la usan; los servicios y las vistas no la tocan.
"""

import os
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool: ConnectionPool | None = None

# La hora del gimnasio, no la del servidor.
#
# Muchas columnas (facturas.fecha, pagos_fiado.fecha, bitacora.fecha y
# otras) traen DEFAULT CURRENT_TIMESTAMP, o sea que la hora la pone
# PostgreSQL y no Python. PostgreSQL no usa la zona del sistema
# operativo: trae la suya propia, que el paquete de Debian deja en
# Etc/UTC. Por eso "timedatectl set-timezone" arregla el reloj de
# Python y deja la base cinco horas adelantada, y las ventas de la
# noche quedan con la fecha del dia siguiente.
#
# Se fija aqui, en cada conexion, y no solo en el servidor: asi viaja
# con la aplicacion y sobrevive a una reinstalacion de PostgreSQL o a
# una maquina nueva mal configurada.
ZONA_HORARIA = os.getenv("TOTEM_ZONA_HORARIA", "America/Guayaquil")


def init_pool(dsn: str, min_size: int = 1, max_size: int = 5) -> None:
    """Crea el pool de conexiones. Se llama una vez, al arrancar la app."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row, "options": f"-c timezone={ZONA_HORARIA}"},
            open=True,
        )


def cerrar_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def obtener_cursor(commit: bool = False):
    """Entrega un cursor dentro de una transacción.

    Con commit=True la transacción se confirma al salir sin error; si algo
    falla, psycopg hace rollback automáticamente al cerrar el contexto.
    """
    if _pool is None:
        raise RuntimeError("El pool no está inicializado. Llama a init_pool() primero.")

    with _pool.connection() as conexion:
        with conexion.cursor() as cursor:
            yield cursor
        if commit:
            conexion.commit()
        else:
            conexion.rollback()
