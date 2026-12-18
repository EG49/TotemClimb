"""Rutas del cobro."""

import json

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.security import login_requerido
from app.services.bloque_service import TOPE_CONSUMIDOR_FINAL
from app.services.cliente_service import ClienteService
from app.services.cobro_service import CobroService
from app.services.correo_service import CorreoNoConfigurado, ServicioCorreo
from app.services.validaciones import ErrorValidacion

bp = Blueprint("cobrar", __name__, url_prefix="/cobrar")


def _extraer_items(formulario) -> list[dict]:
    """Lee las líneas del formulario.

    Llegan como JSON en un campo oculto, porque la tabla de ítems se
    arma en el navegador. Solo se confía en el tipo, el id y la
    cantidad: los precios se vuelven a leer de la base.
    """
    crudo = formulario.get("items_json", "[]")
    try:
        items = json.loads(crudo)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    return [
        {
            "tipo": i.get("tipo"),
            "id_item": i.get("id_item"),
            "cantidad": i.get("cantidad", 1),
        }
        for i in items
        if isinstance(i, dict)
    ]


def _pintar(servicio, clientes, **extra):
    """Dibuja la pantalla de cobro.

    La pantalla se arma en dos sitios: al entrar y al volver con
    errores. Lo que es igual en ambos va acá, para que agregar un dato
    nuevo no exija acordarse del otro llamado.
    """
    return render_template(
        "cobrar/cobrar.html",
        catalogo=servicio.catalogo_para_cobrar(),
        iva=servicio.iva_vigente(),
        consumidor_final=clientes.consumidor_final(),
        tope_consumidor_final=TOPE_CONSUMIDOR_FINAL,
        **extra,
    )


@bp.route("/", methods=["GET", "POST"])
@login_requerido
def cobrar():
    servicio = CobroService()
    clientes = ClienteService()

    # Permite llegar desde el alta de un cliente con él ya elegido.
    id_precargado = request.args.get("cliente", type=int)
    cliente = clientes.obtener(id_precargado) if id_precargado else None

    if request.method == "POST":
        try:
            id_factura, convertido = servicio.cobrar(
                request.form.to_dict(),
                _extraer_items(request.form),
                g.empleado["id_empleado"],
            )
        except ErrorValidacion as e:
            # Hay avisos que no son errores: se puede continuar
            # confirmando. Salen en amarillo para que no se lean como
            # "esto no se puede hacer". Si vino cualquier otra cosa
            # junto con el aviso, manda el error y va en rojo.
            AVISOS = {"dia_semana", "pase_encadenado"}
            solo_avisos = bool(e.errores) and set(e.errores) <= AVISOS
            flash(list(e.errores.values())[0],
                  "aviso" if solo_avisos else "error")
            seleccionado = request.form.get("id_cliente", type=int)
            id_pareja = request.form.get("id_cliente_pareja", type=int)
            # Lo que ya estaba agregado vuelve a la pantalla. Antes se
            # perdía con cualquier error y había que armarlo de nuevo.
            return _pintar(
                servicio,
                clientes,
                cliente=clientes.obtener(seleccionado) if seleccionado else None,
                pareja=clientes.obtener(id_pareja) if id_pareja else None,
                items_previos=request.form.get("items_json") or "[]",
                errores=e.errores,
            )

        # El enlace se hace solo, pero tiene que verse: si juntó a dos
        # personas distintas que comparten correo, hay que poder
        # deshacerlo desde la ficha del posible cliente.
        if convertido is not None:
            coach = (
                f" Cuenta como conversión de {convertido.coach_nombre}."
                if convertido.coach_nombre
                else " No tenía coach asignado."
            )
            flash(
                f"{convertido.nombre_completo} venía de una clase de prueba."
                + coach,
                "ok",
            )

        return redirect(url_for("cobrar.comprobante", id_factura=id_factura))

    return _pintar(servicio, clientes, cliente=cliente, errores={})


@bp.route("/comprobante/<int:id_factura>")
@login_requerido
def comprobante(id_factura):
    factura = CobroService().facturas.obtener(id_factura)
    if factura is None:
        abort(404)
    return render_template(
        "cobrar/comprobante.html",
        factura=factura,
        correo_disponible=ServicioCorreo.configurado(),
    )


@bp.route("/comprobante/<int:id_factura>/enviar", methods=["POST"])
@login_requerido
def enviar_comprobante(id_factura):
    """Manda el comprobante al correo del cliente.

    Es una acción del vendedor, nunca automática: mandar un recibo con
    nombre y cédula a una dirección equivocada es filtrar un dato
    personal, así que alguien decide hacerlo y queda en la bitácora.
    """
    factura = CobroService().facturas.obtener(id_factura)
    if factura is None:
        abort(404)

    try:
        destino, electronica, motivo = ServicioCorreo().enviar_factura(
            factura, g.empleado["id_empleado"]
        )
    except CorreoNoConfigurado:
        flash("El envío de correos todavía no está configurado.", "error")
    except ValueError as error:
        flash(str(error), "error")
    else:
        # El envío va en segundo plano: aquí solo se confirma que salió.
        # Se dice cuál de los dos salió y, cuando no es la factura,
        # por qué: si no, quien cobra no entiende por qué al cliente le
        # llegó un recibo interno en lugar de su factura.
        if electronica:
            flash(f"Enviando la factura electrónica a {destino}.", "ok")
        elif motivo == "autorizandose":
            flash(
                f"Se envió el comprobante a {destino}. La factura "
                "electrónica todavía se está autorizando en el SRI; "
                "cuando termine, vuelva a enviar y saldrá la factura.",
                "aviso",
            )
        else:
            flash(f"Enviando el comprobante a {destino}.", "ok")

    # Se vuelve a donde estaba: el botón vive en dos pantallas (el
    # comprobante del cobro y el detalle de la factura), y saltar de una
    # a otra al enviar desorienta.
    return redirect(
        request.referrer or url_for("cobrar.comprobante", id_factura=id_factura)
    )


@bp.route("/buscar-clientes")
@login_requerido
def buscar_clientes():
    """Alimenta los buscadores de clientes: cobro, eventos y panel."""
    termino = request.args.get("q", "").strip()
    if len(termino) < 2:
        return {"clientes": []}

    encontrados, _ = ClienteService().listar(termino, "todos", 1, 8)
    return {
        "clientes": [
            {
                "id": c.id_cliente,
                "nombre": c.nombre_completo,
                "cedula": c.cedula or "—",
                "estado": c.estado_etiqueta,
                # La clave sirve para la clase CSS de la pastilla; la
                # etiqueta es solo el texto que se muestra.
                "estado_clave": c.estado_membresia.lower(),
                "menor": c.tiene_representante,
            }
            for c in encontrados
        ]
    }
