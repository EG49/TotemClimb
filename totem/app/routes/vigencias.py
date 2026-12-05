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
        membresias=MembresiaRepositorio().listar(filtros),
        planes=PlanRepositorio().listar(),
        filtros=filtros,
        estados=ESTADOS,
        errores={},
        datos={},
    )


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
            membresias=MembresiaRepositorio().listar(filtros),
            planes=PlanRepositorio().listar(),
            filtros=filtros,
            estados=ESTADOS,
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
