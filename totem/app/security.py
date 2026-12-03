"""Sesión y control de acceso.

El sistema tiene dos roles: VENDEDOR, que es la vista normal de trabajo, y
ADMIN, que además ve la bitácora y puede cambiar el IVA.
"""

from functools import wraps

from flask import (
    flash,
    g,
    has_request_context,
    redirect,
    session,
    url_for,
)

from app.models.empleado import ROL_ADMIN


def iniciar_sesion(empleado) -> None:
    session.clear()
    session["id_empleado"] = empleado.id_empleado
    session["nombre"] = empleado.nombre_completo
    session["rol"] = empleado.rol
    session.permanent = True


def cerrar_sesion() -> None:
    session.clear()


def empleado_actual() -> dict | None:
    """Datos del empleado en sesión, o None si no hay sesión.

    También devuelve None cuando no hay petición en curso. Eso pasa
    de verdad: las plantillas de correo se renderizan desde un hilo
    de fondo y desde las tareas programadas, donde no existe ninguna
    sesión que consultar. Sin esto, el recordatorio diario de clases
    muere con "Working outside of request context".
    """
    if not has_request_context():
        return None
    if "id_empleado" not in session:
        return None
    return {
        "id_empleado": session["id_empleado"],
        "nombre": session.get("nombre", ""),
        "rol": session.get("rol", ""),
        "es_admin": session.get("rol") == ROL_ADMIN,
    }


def login_requerido(vista):
    """Exige sesión activa."""

    @wraps(vista)
    def envoltura(*args, **kwargs):
        if empleado_actual() is None:
            return redirect(url_for("auth.login"))
        return vista(*args, **kwargs)

    return envoltura


def admin_requerido(vista):
    """Exige sesión activa y rol ADMIN."""

    @wraps(vista)
    def envoltura(*args, **kwargs):
        actual = empleado_actual()
        if actual is None:
            return redirect(url_for("auth.login"))
        if not actual["es_admin"]:
            flash("Esa sección es solo para el administrador.", "error")
            return redirect(url_for("main.panel"))
        return vista(*args, **kwargs)

    return envoltura


def registrar_contexto(app) -> None:
    """Deja al empleado disponible en g y en todas las plantillas."""

    @app.before_request
    def _cargar_empleado():
        g.empleado = empleado_actual()

    @app.context_processor
    def _inyectar_empleado():
        return {"empleado": empleado_actual()}

    @app.context_processor
    def _inyectar_emision():
        """Si este sistema emite al SRI o lo hace otro.

        Va acá y no en cada ruta porque es lo que decide si se ven los
        botones que mandan comprobantes al SRI. Olvidarlo en una
        plantilla deja un botón que emite cuando no debe, y ese botón
        no se nota hasta que alguien lo pulsa.
        """
        from app.services.sri_service import ServicioSri

        return {"sri_activo": ServicioSri().emite_este_sistema()}

    @app.context_processor
    def _inyectar_listas():
        """Las opciones de las listas desplegables, desde el servicio.

        Si la plantilla las escribe a mano y el servicio las valida por
        su cuenta, las dos listas se separan con el primer cambio: se
        agrega una opcion a la pantalla, el servidor la rechaza, y el
        mensaje dice que hay que elegir una opcion valida de una lista
        donde esa opcion aparece. Una sola fuente evita esa discusion.
        """
        from app.services.cliente_service import (
            ETIQUETA_PARENTESCO, GENEROS, PARENTESCOS, TIPOS_SANGRE)

        return {"GENEROS": GENEROS, "TIPOS_SANGRE": TIPOS_SANGRE,
                "PARENTESCOS": PARENTESCOS,
                "ETIQUETA_PARENTESCO": ETIQUETA_PARENTESCO}
