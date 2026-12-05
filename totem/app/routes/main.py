"""Rutas principales: panel general, bitácora y configuración."""

from calendar import monthrange
from datetime import date

from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.repositories.panel_repo import PanelRepositorio
from app.security import admin_requerido, login_requerido
from app.services.calendario_service import CalendarioService, lunes_de
from app.services.bitacora_service import BitacoraService
from app.services.configuracion_service import ConfiguracionService
from app.services.validaciones import ErrorValidacion

bp = Blueprint("main", __name__)

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]
DIAS_SEMANA = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def _armar_avisos(repositorio: PanelRepositorio) -> tuple[list[dict], dict]:
    """Junta los avisos en una sola lista ordenable.

    Cada aviso trae ya su etiqueta, su detalle y sus acciones, para que
    la plantilla solo tenga que pintarlos.
    """
    avisos = []

    vencimientos = repositorio.membresias_por_vencer()
    for v in vencimientos:
        dias = v["dias"]
        if dias < 0:
            detalle = f"Venció hace {abs(dias)} día{'s' if abs(dias) != 1 else ''}"
            clase = "vencido"
            etiqueta = "Vencida"
        elif dias == 0:
            detalle, clase, etiqueta = "Vence hoy", "por_vencer", "Por vencer"
        else:
            detalle = f"Vence en {dias} día{'s' if dias != 1 else ''}"
            clase, etiqueta = "por_vencer", "Por vencer"

        avisos.append(
            {
                "tipo": "por_vencer",
                "clase": clase,
                "etiqueta": etiqueta,
                "cliente": v["cliente_nombre"],
                "subtitulo": f"{v['plan_nombre']} · {v['telefono'] or 'sin celular'}",
                "detalle": f"{detalle} ({v['fecha_fin'].strftime('%d/%m/%Y')})",
                "orden": dias,
                "acciones": [
                    (
                        "Renovar",
                        url_for("cobrar.cobrar", cliente=v["id_cliente"]),
                        "btn-lima small",
                    ),
                    (
                        "Editar",
                        url_for("clientes.editar", id_cliente=v["id_cliente"]),
                        "btn-ghost small",
                    ),
                ],
            }
        )

    mayores = repositorio.mayoria_de_edad()
    for m in mayores:
        avisos.append(
            {
                "tipo": "mayoria",
                "clase": "sin_membresia",
                "etiqueta": "Cumplió 18",
                "cliente": m["cliente_nombre"],
                "subtitulo": f"Representado por {m['representante_nombre']}",
                "detalle": (
                    f"Tiene {m['edad']} años y sigue como menor a cargo. "
                    "Debe firmar su propio contrato."
                ),
                "orden": -1000 + m["edad"],
                "acciones": [
                    (
                        "Ver perfil",
                        url_for("clientes.menor", id_cliente=m["id_cliente"]),
                        "btn-ghost small",
                    )
                ],
            }
        )

    fiadas = repositorio.fiadas_pendientes()
    for f in fiadas:
        avisos.append(
            {
                "tipo": "fiado",
                "clase": "por_vencer",
                "etiqueta": "Por cobrar",
                "cliente": f["cliente_nombre"],
                "subtitulo": f"Factura {f['numero_factura']}",
                "detalle": (
                    f"Debe ${f['saldo_pendiente']:.2f} de ${f['total']:.2f} · "
                    f"hace {f['dias_desde']} día{'s' if f['dias_desde'] != 1 else ''}"
                ),
                "orden": -500 - f["dias_desde"],
                "acciones": [
                    (
                        "Ver factura",
                        url_for("facturas.detalle", id_factura=f["id_factura"]),
                        "btn-ghost small",
                    )
                ],
            }
        )


    # Quiénes están al día. No es un pendiente, es una consulta: no
    # había ninguna pantalla donde verlo, y la vigencia de un socio es
    # lo primero que se pregunta en el mostrador.
    vigentes = repositorio.membresias_vigentes()
    for v in vigentes:
        dias = v["dias"]
        if dias == 0:
            detalle = "Vence hoy"
        elif dias == 1:
            detalle = "Le queda 1 día"
        else:
            detalle = f"Le quedan {dias} días"
        entradas = (f" · {v['dias_restantes']} entradas"
                    if v["dias_restantes"] else "")
        avisos.append(
            {
                "tipo": "vigente",
                "clase": "vigente",
                "etiqueta": "Activa",
                "cliente": v["cliente_nombre"],
                "subtitulo": f"{v['plan_nombre']}{entradas}",
                "detalle": f"{detalle} ({v['fecha_fin'].strftime('%d/%m/%Y')})",
                # Detrás de todo lo que sí necesita acción.
                "orden": 1000 + dias,
                "acciones": [
                    (
                        "Ver ficha",
                        url_for("clientes.editar", id_cliente=v["id_cliente"]),
                        "btn-ghost small",
                    )
                ],
            }
        )

    cumples = repositorio.cumpleanios()
    for c in cumples:
        if c["faltan"] == 0:
            detalle, clase = "Cumple hoy", "vigente"
        elif c["faltan"] == 1:
            detalle, clase = "Cumple mañana", "por_vencer"
        else:
            detalle = f"Cumple en {c['faltan']} días"
            clase = "por_vencer"
        avisos.append(
            {
                "tipo": "cumple",
                "clase": clase,
                "etiqueta": "Cumpleaños",
                "cliente": c["cliente_nombre"],
                "subtitulo": (f"{c['plan_nombre']} · {c['dias_totales']} "
                              f"entradas · {c['telefono'] or 'sin celular'}"),
                "detalle": (f"{detalle} ({c['fecha_cumple'].strftime('%d/%m')}) "
                            f"· cumple {c['cumple']}"),
                "orden": -800 + c["faltan"],
                "acciones": [
                    (
                        "Ver ficha",
                        url_for("clientes.editar", id_cliente=c["id_cliente"]),
                        "btn-ghost small",
                    )
                ],
            }
        )

    avisos.sort(key=lambda a: a["orden"])
    return avisos, {
        "por_vencer": len(vencimientos),
        "mayoria": len(mayores),
        "fiado": len(fiadas),
        "vigente": len(vigentes),
        "cumple": len(cumples),
    }


@bp.route("/")
@login_requerido
def panel():
    repositorio = PanelRepositorio()
    avisos, cuentas = _armar_avisos(repositorio)

    hoy = date.today()
    primero = hoy.replace(day=1)
    ultimo = hoy.replace(day=monthrange(hoy.year, hoy.month)[1])

    calendario = CalendarioService()

    # Solo al admin: quien cobra no puede hacer nada con esto, y un
    # aviso que uno no puede atender se vuelve parte del paisaje.
    respaldo = None
    if g.empleado and g.empleado.get("es_admin"):
        respaldo = ConfiguracionService().estado_del_respaldo()

    return render_template(
        "panel.html",
        stats=repositorio.estadisticas(),
        respaldo=respaldo,
        avisos=avisos,
        cuentas=cuentas,
        hoy=hoy,
        fecha_larga=f"{hoy.day} de {MESES[hoy.month - 1]} de {hoy.year}",
        nombre_mes=f"{MESES[hoy.month - 1].capitalize()} {hoy.year}",
        dias_semana=DIAS_SEMANA,
        huecos=primero.weekday(),
        dias_mes=[
            date(hoy.year, hoy.month, d) for d in range(1, ultimo.day + 1)
        ],
        marcas=calendario.marcas_por_dia(primero, ultimo),
        proximos=calendario.proximos(4),
    )


@bp.route("/bitacora")
@admin_requerido
def bitacora():
    """Registro de acciones. Solo para el ADMIN."""
    accion = request.args.get("accion") or None
    movimientos = BitacoraService().consultar(accion=accion, limite=150)
    return render_template(
        "bitacora.html", movimientos=movimientos, accion=accion or ""
    )


@bp.route("/configuracion", methods=["GET", "POST"])
@admin_requerido
def configuracion():
    """Parámetros del sistema: el IVA y los datos que salen en los correos."""
    servicio = ConfiguracionService()

    if request.method == "POST":
        # Dos formularios distintos en la misma pantalla; los distingue
        # el campo oculto, para que guardar uno no pise al otro.
        if request.form.get("seccion") == "gym":
            try:
                cambiados = servicio.guardar_datos_del_gym(
                    request.form.to_dict(), g.empleado["id_empleado"]
                )
            except ErrorValidacion as e:
                flash(list(e.errores.values())[0], "error")
                return render_template(
                    "configuracion.html",
                    iva=servicio.iva_vigente(),
                    minimo_por_cliente=servicio.minimo_por_cliente(),
                    historial=servicio.historial_iva(),
                    gym=request.form,
                    errores=e.errores,
                )
            flash(
                "Datos del gimnasio actualizados." if cambiados
                else "No cambiaste nada.",
                "ok" if cambiados else "info",
            )
        elif request.form.get("seccion") == "productos":
            try:
                servicio.cambiar_minimo_por_cliente(
                    request.form.get("minimo_por_cliente"),
                    g.empleado["id_empleado"],
                )
            except ErrorValidacion as e:
                flash(list(e.errores.values())[0], "error")
            else:
                flash("Mínimo actualizado.", "ok")
        else:
            try:
                servicio.cambiar_iva(
                    request.form.get("iva_porcentaje"), g.empleado["id_empleado"]
                )
            except ErrorValidacion as e:
                flash(list(e.errores.values())[0], "error")
            else:
                flash("IVA actualizado. Las facturas ya emitidas no cambian.", "ok")
        return redirect(url_for("main.configuracion"))

    datos = servicio.datos_del_gym()
    return render_template(
        "configuracion.html",
        iva=servicio.iva_vigente(),
        minimo_por_cliente=servicio.minimo_por_cliente(),
        historial=servicio.historial_iva(),
        gym={f"gym_{k}": v for k, v in datos.items()},
        errores={},
    )
