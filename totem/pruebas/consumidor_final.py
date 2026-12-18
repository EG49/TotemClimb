"""La venta sin nombre: el consumidor final.

Por que esta prueba existe
--------------------------
El boton es la parte facil. Lo que hay que comprobar son las cuatro
reglas que lo rodean, porque ninguna se ve en la pantalla:

  1. Solo productos. Una membresia a nombre de nadie le abriria el
     torniquete a cualquiera y no tendria deslinde firmado.
  2. Hasta el tope del negocio, que son $20. Arriba de eso se pide la
     cedula.
  3. Nada de fiar: una deuda sin dueño no se cobra nunca y se queda
     en el listado de pendientes para siempre.
  4. La ficha no aparece en el buscador ni en el listado de clientes,
     ni suma en el conteo del panel. No es una persona.

Se prueba por la RUTA y no por el servicio. El cobro pasa por el
formulario, el CSRF y la ruta antes de llegar a las validaciones;
probar el servicio solo dejaria fuera justo ese trecho.

Cada regla se comprueba ademas por el lado que importa: que la venta
que SI corresponde pase. Una regla que rechaza todo tambien pasaria
una prueba que solo mira rechazos.

Uso:  python -m pruebas.consumidor_final
"""
import json
import re
import sys
from decimal import Decimal

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.services.bloque_service import (  # noqa: E402
    TOPE_CONSUMIDOR_FINAL,
    TOPE_DEL_NEGOCIO,
    TOPE_LEGAL_CONSUMIDOR_FINAL,
)


def sesion(cliente, id_empleado):
    with cliente.session_transaction() as s:
        s["id_empleado"] = id_empleado
        s["nombre"] = "Prueba"
        s["rol"] = "ADMIN"


def token_de(cliente, ruta="/cobrar/"):
    r = cliente.get(ruta)
    hallado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                        r.get_data(as_text=True))
    return hallado.group(1) if hallado else None


def facturas_de(app, id_cliente):
    with app.app_context(), obtener_cursor() as cursor:
        cursor.execute(
            "SELECT id_factura, total, estado, saldo_pendiente "
            "  FROM facturas WHERE id_cliente = %s ORDER BY id_factura",
            (id_cliente,))
        return [dict(f) for f in cursor.fetchall()]


def vender(cliente, token, id_cf, items, **extra):
    datos = {
        "csrf_token": token,
        "id_cliente": str(id_cf),
        "items_json": json.dumps(items),
        "acompaniantes_json": "[]",
        "forma_cobro": "completo",
        "metodo_pago": "EFECTIVO",
    }
    datos.update(extra)
    return cliente.post("/cobrar/", data=datos, follow_redirects=True)


def main():
    app = crear_app()
    fallas = []

    # --- El tope, que es aritmetica y no necesita base ------------
    if TOPE_DEL_NEGOCIO != Decimal("20.00"):
        fallas.append(f"el tope del negocio quedo en {TOPE_DEL_NEGOCIO}, "
                      "y el gimnasio dijo 20")
    if TOPE_CONSUMIDOR_FINAL > TOPE_LEGAL_CONSUMIDOR_FINAL:
        fallas.append(f"el tope aplicado ({TOPE_CONSUMIDOR_FINAL}) pasa el "
                      f"de ley ({TOPE_LEGAL_CONSUMIDOR_FINAL}): el SRI lo "
                      "rechazaria con el error 69")
    else:
        print(f"tope: se aplica ${TOPE_CONSUMIDOR_FINAL} "
              f"(negocio ${TOPE_DEL_NEGOCIO}, ley "
              f"${TOPE_LEGAL_CONSUMIDOR_FINAL})")

    with app.app_context():
        with obtener_cursor() as cursor:
            cursor.execute("SELECT id_empleado FROM empleados "
                           " ORDER BY id_empleado LIMIT 1")
            fila = cursor.fetchone()
            if fila is None:
                print("FALLA no hay empleados en la base")
                return 1
            id_empleado = fila["id_empleado"]

            cursor.execute(
                "SELECT id_cliente, nombre, apellido, cedula "
                "  FROM clientes WHERE es_sistema")
            cf = cursor.fetchone()
            if cf is None:
                print("FALLA no existe la ficha del consumidor final. "
                      "Falta correr Sql/alter-consumidor-final.sql")
                return 1
            id_cf = cf["id_cliente"]
            if cf["cedula"]:
                fallas.append(f"la ficha tiene cedula {cf['cedula']}; "
                              "deberia ir sin cedula y resolverse al "
                              "exportar")

            # Un producto barato para la venta que si corresponde, y
            # la cantidad con la que se pasa del tope.
            cursor.execute(
                "SELECT id_producto, nombre, precio FROM productos "
                " WHERE activo AND precio > 0 ORDER BY precio LIMIT 1")
            prod = cursor.fetchone()

            # El plan MÁS BARATO, y tiene que costar menos que el
            # tope. Con uno caro la venta se rechazaría por el tope
            # igual, y la prueba de la regla de membresías no probaría
            # nada: pasaria con la regla borrada. Pasó de verdad: el
            # primer plan por id cuesta $65.
            cursor.execute(
                "SELECT id_plan, nombre, precio FROM planes_membresia "
                " WHERE activo ORDER BY precio, id_plan LIMIT 1")
            plan = cursor.fetchone()

    if prod is None or plan is None:
        print("FALLA hace falta al menos un producto y un plan activos")
        return 1
    if Decimal(str(plan["precio"])) > TOPE_CONSUMIDOR_FINAL:
        print(f"FALLA el plan mas barato es '{plan['nombre']}' a "
              f"${plan['precio']}, por encima del tope de "
              f"${TOPE_CONSUMIDOR_FINAL}. Asi la prueba de la regla de "
              "membresias no prueba nada: la venta se rechazaria por el "
              "tope con la regla borrada. Hace falta un plan mas barato "
              "en el catalogo.")
        return 1

    precio = Decimal(str(prod["precio"]))
    # Cuantas unidades hacen falta para pasarse del tope.
    de_mas = int(TOPE_CONSUMIDOR_FINAL / precio) + 2
    antes = len(facturas_de(app, id_cf))

    with app.test_client() as cliente:
        sesion(cliente, id_empleado)

        # --- La pantalla trae el boton ---------------------------
        pagina = cliente.get("/cobrar/")
        cuerpo = pagina.get_data(as_text=True)
        if "btn-consumidor-final" not in cuerpo:
            fallas.append("la pantalla de cobro no trae el boton de "
                          "consumidor final")
        elif str(id_cf) not in cuerpo:
            fallas.append("el boton esta pero no lleva el id de la ficha")
        else:
            print("pantalla: el boton esta y apunta a la ficha")

        # --- No se encuentra buscandola --------------------------
        for termino in ("consumidor", "final"):
            r = cliente.get(f"/cobrar/buscar-clientes?q={termino}")
            if r.status_code != 200:
                fallas.append(f"el buscador devolvio {r.status_code} "
                              f"con '{termino}'")
                break
            encontrados = (r.get_json() or {}).get("clientes", [])
            if any(c["id"] == id_cf for c in encontrados):
                fallas.append(f"el buscador devuelve la ficha de sistema "
                              f"con '{termino}'")
                break
        else:
            print("buscador: la ficha no sale entre los clientes")

        r = cliente.get("/clientes/?busqueda=consumidor")
        if f'/clientes/{id_cf}"' in r.get_data(as_text=True):
            fallas.append("la ficha de sistema sale en el listado de "
                          "clientes")
        else:
            print("listado: la ficha no sale")

        token = token_de(cliente)
        if not token:
            print("FALLA no se pudo sacar el token de /cobrar/")
            return 1

        # --- 1. Un producto barato SI se vende -------------------
        vender(cliente, token, id_cf,
               [{"tipo": "producto", "id_item": prod["id_producto"],
                 "cantidad": 1}])
        hechas = facturas_de(app, id_cf)
        if len(hechas) != antes + 1:
            fallas.append(f"la venta de un producto al consumidor final "
                          f"no quedo ({len(hechas) - antes} facturas nuevas)")
        else:
            print(f"venta: {prod['nombre']} ${precio} quedo facturado")

        quedan = len(facturas_de(app, id_cf))

        # --- 2. Una membresia NO ---------------------------------
        r = vender(cliente, token, id_cf,
                   [{"tipo": "plan", "id_item": plan["id_plan"],
                     "cantidad": 1}])
        if len(facturas_de(app, id_cf)) != quedan:
            fallas.append(f"se vendio '{plan['nombre']}' al consumidor "
                          "final: una membresia sin dueño abre el "
                          "torniquete a cualquiera")
        elif "consumidor final es solo para" not in r.get_data(as_text=True):
            fallas.append("la membresia no se vendio, pero el aviso que "
                          "sale no explica por que")
        else:
            print("membresia: rechazada, con su motivo en pantalla")

        # --- 3. Pasarse del tope NO ------------------------------
        r = vender(cliente, token, id_cf,
                   [{"tipo": "producto", "id_item": prod["id_producto"],
                     "cantidad": de_mas}])
        if len(facturas_de(app, id_cf)) != quedan:
            fallas.append(f"se facturaron {de_mas} x ${precio} al "
                          f"consumidor final, por encima del tope de "
                          f"${TOPE_CONSUMIDOR_FINAL}")
        elif f"${TOPE_CONSUMIDOR_FINAL:.2f}" not in r.get_data(as_text=True):
            fallas.append("se rechazo por el tope pero el aviso no dice "
                          "cual es el tope")
        else:
            print(f"tope: {de_mas} x ${precio} rechazado")

        # --- 4. Fiar NO ------------------------------------------
        r = vender(cliente, token, id_cf,
                   [{"tipo": "producto", "id_item": prod["id_producto"],
                     "cantidad": 1}],
                   forma_cobro="fiar", monto_recibido="0")
        if len(facturas_de(app, id_cf)) != quedan:
            fallas.append("se fio al consumidor final: esa deuda no se le "
                          "puede cobrar a nadie")
        else:
            print("fiado: rechazado")

        # --- 5. La ficha no se abre ni se edita ------------------
        #
        # La URL de la ficha es /clientes/<id>, no /clientes/<id>/editar.
        # Con la ruta equivocada el POST daba 404, el nombre no
        # cambiaba y esta comprobacion pasaba sin comprobar nada:
        # pasaba igual con el candado borrado. Por eso primero se
        # exige que la ficha de un cliente NORMAL si se abra, que es
        # lo que demuestra que la ruta es la buena.
        with app.app_context(), obtener_cursor(commit=True) as cursor:
            cursor.execute(
                "INSERT INTO clientes (nombre, apellido) "
                "VALUES ('Normal', 'DePrueba') RETURNING id_cliente")
            id_normal = cursor.fetchone()["id_cliente"]
        try:
            if cliente.get(f"/clientes/{id_normal}").status_code != 200:
                fallas.append("la ficha de un cliente normal no abre: la "
                              "prueba de la ficha de sistema no demuestra "
                              "nada")
            elif cliente.get(f"/clientes/{id_cf}").status_code != 404:
                fallas.append("la ficha del consumidor final se abre; "
                              "deberia ser 404")
            else:
                token_ficha = token_de(cliente, f"/clientes/{id_normal}")
                cliente.post(f"/clientes/{id_cf}",
                             data={"csrf_token": token_ficha,
                                   "nombre": "Otro", "apellido": "Nombre",
                                   "cedula": "1726019787"},
                             follow_redirects=True)
                with app.app_context(), obtener_cursor() as cursor:
                    cursor.execute(
                        "SELECT nombre FROM clientes WHERE id_cliente = %s",
                        (id_cf,))
                    ahora = cursor.fetchone()["nombre"]
                if ahora != "Consumidor":
                    fallas.append(f"la ficha de sistema se dejo renombrar: "
                                  f"quedo como '{ahora}'")
                else:
                    print("ficha: no abre y no se deja renombrar")

                # El candado de abajo, aparte.
                #
                # La ruta corta el paso con un 404, asi que el
                # guardado del servicio no se alcanza por la pantalla
                # y borrarlo no rompería la prueba de arriba. Se
                # llama derecho para que las dos capas esten
                # comprobadas y no solo la de afuera.
                # Se mira el MOTIVO y no solo que reviente: un
                # "except Exception" pelado tambien atrapa un error de
                # validacion por la cedula de mentira, y entonces
                # pasaria con el candado borrado. Pasó de verdad.
                from app.services.cliente_service import ClienteService
                datos = {"nombre": "Otro", "apellido": "Nombre",
                         "cedula": "1726019787", "telefono": "0999999999"}
                with app.app_context():
                    try:
                        ClienteService().actualizar(id_cf, datos, id_empleado)
                    except Exception as error:  # noqa: BLE001
                        if "sistema" in str(error).lower():
                            print("servicio: tambien se niega a editarla")
                        else:
                            fallas.append(
                                f"el servicio fallo por otra cosa, no por "
                                f"ser ficha de sistema: {error}")
                    else:
                        fallas.append("el servicio edito la ficha de "
                                      "sistema sin quejarse")
        finally:
            with app.app_context(), obtener_cursor(commit=True) as cursor:
                cursor.execute("DELETE FROM clientes WHERE id_cliente = %s",
                               (id_normal,))

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA {f}")
        return 1
    print("todo bien")
    return 0


if __name__ == "__main__":
    sys.exit(main())
