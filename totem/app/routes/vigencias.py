"""Ventana de administración de vigencias.

Por qué "Vigencias" y no "Membresías"
-------------------------------------
Porque esta pantalla lista todo: pases del día, promos, paquetes y
mensualidades. Y en el panel "Membresías activas" ya significa otra
cosa, planes de 30 días o más.

La misma palabra con dos alcances en la misma aplicación no se
descubre: se decide con el número que se miró primero. Además
"vigencia" es la palabra que el código ya usa en todos lados
—vigente_hasta, mover_vigencia, fin_vigencia_actual—, así que la
pantalla se llama como lo que maneja.

Para qué existe
---------------
Dos cosas que no son una venta y que igual hay que poder hacer:

  * Registrar vigencias que se cobraron antes de que existiera el
    sistema. Esa plata ya está facturada en el otro lado, así que acá
    no se cobra: se deja constancia del acceso, no del ingreso.
  * Mover la fecha de inicio de una membresía ya vendida.

Solo administrador. Las dos mueven el acceso de una persona sin que
medie una venta, y eso no lo decide quien está en el mostrador.
"""

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   url_for)

from app.repositories.catalogo_repo import PlanRepositorio
from app.repositories.factura_repo import MembresiaRepositorio
from app.security import admin_requerido
from app.services.membresia_service import MembresiaService
from app.services.validaciones import ErrorValidacion

bp = Blueprint("vigencias", __name__, url_prefix="/vigencias")

# Cuántas filas trae la pantalla. Si la lista llega al tope, la
# pantalla lo dice: una lista cortada en silencio es peor que una
# lista larga, porque se la lee como si estuviera completa.
POR_PANTALLA = 500

ESTADOS = [
    ("vigentes", "Vigentes"),
    ("vencidas", "Vencidas"),
    ("historicas", "Cargas históricas"),
    ("todas", "Todas"),
]


@bp.get("/")
@admin_requerido
def lista():
    filtros = {
        "estado": request.args.get("estado", "vigentes"),
        "q": (request.args.get("q") or "").strip(),
    }
    return render_template(
        "vigencias/lista.html",
        **_contexto(filtros), errores={}, datos={},
    )


def _contexto(filtros: dict) -> dict:
    """Lo que la pantalla necesita, armado en un solo lugar.

    Va en una función porque la vista y el formulario que falla
    arman lo mismo. Repetido en los dos, el día que se agregue un
    dato se agrega en uno solo y la pantalla de error sale distinta
    de la normal, que es justo cuando menos ayuda.
    """
    filas = MembresiaRepositorio().listar(filtros, limite=POR_PANTALLA)
    return {
        "membresias": filas,
        # Las filas no son personas: quien tiene la mensualidad y un
        # paquete de pases aparece dos veces, con razón. Se muestran
        # las dos cifras porque el panel cuenta personas y esta
        # pantalla cuenta vigencias, y dos números parecidos con
        # nombres parecidos terminan en una decisión equivocada.
        "personas": len({f["id_cliente"] for f in filas}),
        "cortada": len(filas) >= POR_PANTALLA,
        "por_pantalla": POR_PANTALLA,
        "planes": PlanRepositorio().listar(),
        "filtros": filtros,
        "estados": ESTADOS,
    }


@bp.post("/historica")
@admin_requerido
def crear_historica():
    """Registra una vigencia cobrada fuera del sistema.

    No cobra nada. El monto real queda en la nota, que es texto: así
    ninguna suma de dinero puede incluirlo por descuido.
    """
    servicio = MembresiaService()
    try:
        creada = servicio.crear_historica(request.form,
                                          g.empleado["id_empleado"])
    except ErrorValidacion as e:
        # Los datos vuelven a la pantalla. Un formulario que se borra
        # al fallar obliga a escribirlo todo de nuevo, y a la segunda
        # vez la gente escribe cualquier cosa con tal de salir.
        filtros = {"estado": request.args.get("estado", "vigentes"), "q": ""}
        return render_template(
            "vigencias/lista.html",
            **_contexto(filtros),
            errores=e.errores,
            datos=request.form,
            abrir_formulario=True,
        ), 400

    flash(f"Vigencia registrada: {creada['plan_nombre']}, del "
          f"{creada['fecha_inicio']:%d/%m/%Y} al "
          f"{creada['fecha_fin']:%d/%m/%Y}. No se cobró nada.", "exito")
    return redirect(url_for("vigencias.lista"))


@bp.post("/<int:id_membresia>/inicio")
@admin_requerido
def cambiar_inicio(id_membresia):
    servicio = MembresiaService()
    try:
        movida = servicio.cambiar_inicio(
            id_membresia, request.form.get("fecha_inicio"),
            g.empleado["id_empleado"])
    except ErrorValidacion as e:
        flash(list(e.errores.values())[0], "error")
    else:
        flash(f"{movida['plan_nombre']}: ahora vale del "
              f"{movida['fecha_inicio']:%d/%m/%Y} al "
              f"{movida['fecha_fin']:%d/%m/%Y}.", "exito")
    return redirect(url_for("vigencias.lista",
                            estado=request.args.get("estado", "vigentes")))
