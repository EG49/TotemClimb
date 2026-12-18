"""Rutas del módulo de clientes."""

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.security import admin_requerido, login_requerido
from app.repositories.catalogo_repo import PlanRepositorio
from app.repositories.cliente_repo import CAMPOS as CAMPOS_ESCRIBIBLES
from app.services.cliente_service import ClienteService
from app.services.membresia_service import MembresiaService
from app.services.correo_dominio import (
    dominio_de,
    dominio_recibe_correo,
    sugerir_dominio,
)
from app.services.validaciones import ErrorValidacion


bp = Blueprint("clientes", __name__, url_prefix="/clientes")

POR_PAGINA = 20


# Los campos que el formulario precarga al editar.
#
# Se derivan de los que el repositorio sabe escribir, en vez de
# escribirlos otra vez. Esta lista existia aparte y se quedo vieja al
# agregar tipo de sangre y direccion: el formulario aparecia en blanco
# cada vez que alguien editaba una ficha, sin un error, sin un aviso,
# y al guardar borraba lo que no habia mostrado.
#
# El representante no se escoge en este formulario: se asigna al crear
# un menor desde la ficha de su representante.
CAMPOS_FORMULARIO = tuple(c for c in CAMPOS_ESCRIBIBLES
                          if c != "id_representante")


def _a_formulario(cliente) -> dict:
    """Convierte un Cliente en el diccionario que espera la plantilla."""
    datos = {c: getattr(cliente, c) for c in CAMPOS_FORMULARIO}
    if datos["fecha_nacimiento"]:
        datos["fecha_nacimiento"] = datos["fecha_nacimiento"].isoformat()
    return datos



def _extraer_menores(formulario) -> list[dict]:
    """Reconstruye las tarjetas de menores del formulario.

    Los campos llegan como menor_nombre, menor_apellido, etc., repetidos
    una vez por tarjeta; getlist los devuelve en orden.
    """
    nombres = formulario.getlist("menor_nombre")
    apellidos = formulario.getlist("menor_apellido")
    fechas = formulario.getlist("menor_fecha_nacimiento")
    cedulas = formulario.getlist("menor_cedula")
    sangres = formulario.getlist("menor_tipo_sangre")
    parentescos = formulario.getlist("menor_parentesco_representante")

    def en(lista, i):
        return lista[i] if i < len(lista) else ""

    menores = []
    for i in range(len(nombres)):
        menores.append(
            {
                "nombre": nombres[i],
                "apellido": en(apellidos, i),
                "fecha_nacimiento": en(fechas, i),
                "cedula": en(cedulas, i),
                "tipo_sangre": en(sangres, i),
                "parentesco_representante": en(parentescos, i),
            }
        )
    return menores


@bp.route("/")
@login_requerido
def lista():
    busqueda = request.args.get("q", "").strip() or None
    filtro = request.args.get("filtro", "todos")
    pagina = max(request.args.get("pagina", 1, type=int), 1)

    servicio = ClienteService()
    clientes, total = servicio.listar(busqueda, filtro, pagina, POR_PAGINA)
    paginas = max((total + POR_PAGINA - 1) // POR_PAGINA, 1)

    return render_template(
        "clientes/lista.html",
        clientes=clientes,
        total=total,
        pagina=pagina,
        paginas=paginas,
        busqueda=busqueda or "",
        filtro=filtro,
        conteos=servicio.conteos(),
    )


@bp.route("/nuevo", methods=["GET", "POST"])
@login_requerido
def nuevo():
    if request.method == "POST":
        try:
            id_cliente = ClienteService().crear(
                request.form.to_dict(),
                _extraer_menores(request.form),
                g.empleado["id_empleado"],
            )
        except ErrorValidacion as e:
            flash("Revise los campos marcados.", "error")
            return render_template(
                "clientes/formulario.html",
                cliente=None,
                datos=request.form,
                menores=_extraer_menores(request.form),
                errores=e.errores,
            )

        flash("Cliente registrado.", "ok")
        if request.form.get("cobrar_ahora") == "1":
            return redirect(url_for("cobrar.cobrar", cliente=id_cliente))
        return redirect(url_for("clientes.editar", id_cliente=id_cliente))

    return render_template(
        "clientes/formulario.html",
        cliente=None,
        datos={},
        menores=[],
        errores={},
    )


@bp.route("/<int:id_cliente>", methods=["GET", "POST"])
@login_requerido
def editar(id_cliente):
    servicio = ClienteService()
    cliente = servicio.obtener(id_cliente)
    # El consumidor final no tiene ficha que abrir. No sale en el
    # listado, pero la URL se escribe a mano, y sin esto la pantalla
    # se abría y el guardado moría con un error 500 en vez de decir
    # que ahí no hay nada.
    if cliente is None or cliente.es_sistema:
        abort(404)

    # Un menor se edita en su propia pantalla, que además muestra el
    # representante y el aviso de mayoría de edad.
    if cliente.tiene_representante:
        return redirect(url_for("clientes.menor", id_cliente=id_cliente))

    if request.method == "POST":
        try:
            servicio.actualizar(
                id_cliente, request.form.to_dict(), g.empleado["id_empleado"]
            )
        except ErrorValidacion as e:
            flash("Revise los campos marcados.", "error")
            return render_template(
                "clientes/formulario.html",
                cliente=cliente,
                datos=request.form,
                menores=servicio.menores_de(id_cliente),
                **_contexto_membresias(id_cliente),
                errores=e.errores,
            )

        flash("Cambios guardados.", "ok")
        return redirect(url_for("clientes.editar", id_cliente=id_cliente))

    return render_template(
        "clientes/formulario.html",
        cliente=cliente,
        datos=_a_formulario(cliente),
        menores=servicio.menores_de(id_cliente),
        **_contexto_membresias(id_cliente),
        errores={},
    )


@bp.route("/<int:id_cliente>/menor", methods=["GET", "POST"])
@login_requerido
def menor(id_cliente):
    servicio = ClienteService()
    cliente = servicio.obtener(id_cliente)
    if cliente is None:
        abort(404)
    if not cliente.tiene_representante:
        return redirect(url_for("clientes.editar", id_cliente=id_cliente))

    if request.method == "POST":
        try:
            servicio.actualizar(
                id_cliente, request.form.to_dict(), g.empleado["id_empleado"]
            )
        except ErrorValidacion as e:
            flash("Revise los campos marcados.", "error")
            return render_template(
                "clientes/menor.html", cliente=cliente, datos=request.form,
                **_contexto_membresias(id_cliente),
                errores=e.errores,
            )

        flash("Cambios guardados.", "ok")
        return redirect(url_for("clientes.menor", id_cliente=id_cliente))

    return render_template(
        "clientes/menor.html", cliente=cliente, datos=_a_formulario(cliente),
        **_contexto_membresias(id_cliente), errores={}
    )


@bp.route("/<int:id_cliente>/quitar-representante", methods=["POST"])
@login_requerido
def quitar_representante(id_cliente):
    ClienteService().quitar_representante(id_cliente, g.empleado["id_empleado"])
    flash("El cliente quedó como titular independiente.", "ok")
    return redirect(url_for("clientes.editar", id_cliente=id_cliente))


@bp.route("/revisar-correo")
@login_requerido
def revisar_correo():
    """Revisa un correo mientras se lo escribe, para el aviso en pantalla.

    Esto es solo para avisar antes de guardar. La validación de verdad
    la hace ClienteService al guardar, porque esta ruta se puede saltar
    y el navegador no es de fiar.
    """
    correo = (request.args.get("correo") or "").strip().lower()
    if not correo or "@" not in correo:
        return jsonify({"aviso": None, "tipo": None})

    dominio = dominio_de(correo)
    if not dominio_recibe_correo(dominio):
        return jsonify({
            "tipo": "error",
            "aviso": f"El dominio «{dominio}» no recibe correo.",
        })

    sugerencia = sugerir_dominio(correo)
    if sugerencia:
        return jsonify({
            "tipo": "duda",
            "aviso": f"¿Quiso decir {sugerencia}?",
            "sugerencia": sugerencia,
        })
    return jsonify({"aviso": None, "tipo": None})


def _contexto_membresias(id_cliente: int) -> dict:
    """Lo que la sección de membresías de la ficha necesita.

    Va en una función porque la ficha se dibuja en cuatro lugares: el
    adulto y el menor, cada uno en su versión normal y en la que vuelve
    con errores. Repetido en los cuatro, el día que se agregue un dato
    se agrega en tres y la pantalla de error sale distinta de la
    normal, que es justo cuando menos ayuda. Ya pasó con la lista de
    campos del formulario.
    """
    return {
        "membresias": MembresiaService().listar_de_cliente(id_cliente),
        "planes": PlanRepositorio().listar(),
    }


@bp.post("/<int:id_cliente>/membresias/historica")
@admin_requerido
def registrar_membresia_pasada(id_cliente):
    """Registra una membresía cobrada antes de que existiera el sistema.

    No cobra nada: esa plata ya está facturada en el otro lado, y
    cobrarla de nuevo haría que dos sistemas reclamen el mismo
    ingreso. El monto real queda en la nota, que es texto, así que
    ninguna suma puede incluirlo por descuido.

    Va en la ficha y no en una pantalla aparte porque acá ya se sabe
    de quién es: no hace falta buscar a la persona, y una pantalla
    menos es una pantalla menos donde perderse.
    """
    formulario = request.form.to_dict()
    formulario["id_cliente"] = str(id_cliente)
    try:
        creada = MembresiaService().crear_historica(
            formulario, g.empleado["id_empleado"])
    except ErrorValidacion as e:
        flash(list(e.errores.values())[0], "error")
    else:
        flash(f"Membresía registrada: {creada['plan_nombre']}, del "
              f"{creada['fecha_inicio']:%d/%m/%Y} al "
              f"{creada['fecha_fin']:%d/%m/%Y}. No se cobró nada.", "ok")
    destino = ("clientes.menor" if servicio_es_menor(id_cliente)
               else "clientes.editar")
    return redirect(url_for(destino, id_cliente=id_cliente))


@bp.post("/<int:id_cliente>/membresias/<int:id_membresia>/inicio")
@admin_requerido
def cambiar_inicio_membresia(id_cliente, id_membresia):
    """Corrige a mano desde cuándo vale una membresía.

    Solo administrador: mueve el acceso de una persona sin que medie
    una venta, y eso no lo decide quien está en el mostrador.
    """
    servicio = MembresiaService()
    try:
        movida = servicio.cambiar_inicio(
            id_membresia, request.form.get("fecha_inicio"),
            g.empleado["id_empleado"])
    except ErrorValidacion as e:
        flash(list(e.errores.values())[0], "error")
    else:
        flash(
            f"{movida['plan_nombre']}: ahora vale del "
            f"{movida['fecha_inicio']:%d/%m/%Y} al "
            f"{movida['fecha_fin']:%d/%m/%Y}.", "exito")
    destino = ("clientes.menor" if servicio_es_menor(id_cliente)
               else "clientes.editar")
    return redirect(url_for(destino, id_cliente=id_cliente))


def servicio_es_menor(id_cliente: int) -> bool:
    cliente = ClienteService().obtener(id_cliente)
    return bool(cliente and cliente.tiene_representante)
