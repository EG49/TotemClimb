"""Cargar una membresia pasada desde la ficha del cliente.

Por que esta prueba existe
--------------------------
El formulario vive dentro de la seccion "Membresias" de la ficha, que
hasta ahora no se dibujaba cuando el cliente no tenia ninguna. Ahi
estaba la trampa: el boton habria quedado escondido justo para quien
mas lo necesita, el que todavia no tiene ninguna membresia cargada. Se
comprueba con las dos clases de cliente, con membresias y sin ellas.

Y se comprueba el permiso con un token valido, sacado de una pantalla
que el mostrador si puede abrir. Sin eso el POST muere en el CSRF, no
llega al control de permisos y la prueba pasaria igual con el
decorador borrado.

Lo que la carga NO debe hacer —mover plata— se comprueba aparte, en
pruebas/vigencia_historica.py, que compara 26 cifras antes y despues.

Uso:  python -m pruebas.membresia_pasada
"""
import re
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402

ROL_ADMIN = "ADMIN"
ROL_MOSTRADOR = "EMPLEADO"
BOTON = "Registrar una pasada"


def sesion(cliente, id_empleado, rol):
    with cliente.session_transaction() as s:
        s["id_empleado"] = id_empleado
        s["nombre"] = "Prueba"
        s["rol"] = rol


def token_de(cliente, rutas):
    for ruta in rutas:
        r = cliente.get(ruta)
        if r.status_code != 200:
            continue
        hallado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                            r.get_data(as_text=True))
        if hallado:
            return hallado.group(1)
    return None


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor() as cursor:
            cursor.execute("SELECT id_empleado FROM empleados "
                           " ORDER BY id_empleado LIMIT 1")
            id_empleado = cursor.fetchone()["id_empleado"]

            # Uno CON membresias y otro SIN ninguna. El segundo es el
            # que importa: es donde la tarjeta no se dibujaba.
            cursor.execute(
                """SELECT c.id_cliente FROM clientes c
                    WHERE c.id_representante IS NULL AND NOT c.es_sistema
                      AND EXISTS (SELECT 1 FROM membresias m
                                   WHERE m.id_cliente = c.id_cliente)
                    ORDER BY c.id_cliente LIMIT 1""")
            fila = cursor.fetchone()
            con_membresias = fila["id_cliente"] if fila else None

            cursor.execute(
                """SELECT c.id_cliente FROM clientes c
                    WHERE c.id_representante IS NULL AND NOT c.es_sistema
                      AND NOT EXISTS (SELECT 1 FROM membresias m
                                       WHERE m.id_cliente = c.id_cliente)
                    ORDER BY c.id_cliente LIMIT 1""")
            fila = cursor.fetchone()
            sin_membresias = fila["id_cliente"] if fila else None

    if sin_membresias is None:
        print("(no hay ningun cliente sin membresias: se crea uno)")
        with app.app_context():
            with obtener_cursor(commit=True) as cursor:
                cursor.execute(
                    "INSERT INTO clientes (nombre, apellido) "
                    "VALUES ('SinMembresias', 'Prueba') RETURNING id_cliente")
                sin_membresias = cursor.fetchone()["id_cliente"]
        creado = sin_membresias
    else:
        creado = None

    try:
        with app.test_client() as cliente:
            sesion(cliente, id_empleado, ROL_ADMIN)
            for etiqueta, id_c in [("con membresias", con_membresias),
                                   ("sin ninguna", sin_membresias)]:
                if id_c is None:
                    continue
                r = cliente.get(f"/clientes/{id_c}")
                if r.status_code != 200:
                    fallas.append(f"la ficha de {etiqueta} devolvio "
                                  f"{r.status_code}")
                    continue
                cuerpo = r.get_data(as_text=True)
                if BOTON not in cuerpo:
                    fallas.append(f"la ficha de un cliente {etiqueta} no "
                                  "trae el boton de cargar una pasada")
                elif "Dónde quedó el cobro" not in cuerpo:
                    fallas.append(f"la ficha de un cliente {etiqueta} trae el "
                                  "boton pero no el formulario")
                else:
                    print(f"admin, cliente {etiqueta}: el formulario esta")

            # El camino completo: el admin manda el formulario y la
            # membresia queda. Probar el servicio aparte deja fuera
            # justo el trecho de la ruta, que es donde estuvo el
            # defecto de los pases cobrados a $10.
            token = token_de(cliente, [f"/clientes/{sin_membresias}"])
            hoy = date.today()
            with app.app_context(), obtener_cursor() as cursor:
                cursor.execute("SELECT id_plan FROM planes_membresia "
                               " WHERE activo ORDER BY id_plan LIMIT 1")
                id_plan = cursor.fetchone()["id_plan"]
            r = cliente.post(
                f"/clientes/{sin_membresias}/membresias/historica",
                data={"csrf_token": token, "id_plan": str(id_plan),
                      "fecha_inicio": (hoy - timedelta(days=30)).isoformat(),
                      "fecha_fin": hoy.isoformat(),
                      "nota_historica": "$65 efectivo, cobrado antes del "
                                        "sistema."},
                follow_redirects=True)
            with app.app_context(), obtener_cursor() as cursor:
                cursor.execute(
                    """SELECT f.numero_factura, f.total, f.es_carga_historica
                         FROM membresias m
                         JOIN facturas f ON f.id_factura = m.id_factura
                        WHERE m.id_cliente = %s""", (sin_membresias,))
                creadas = cursor.fetchall()
            if len(creadas) != 1:
                fallas.append(f"el admin mando el formulario y quedaron "
                              f"{len(creadas)} membresias ({r.status_code})")
            elif not creadas[0]["es_carga_historica"] or creadas[0]["total"]:
                fallas.append(f"el respaldo quedo mal: "
                              f"{dict(creadas[0])}")
            else:
                print(f"admin: el formulario crea la membresia "
                      f"({creadas[0]['numero_factura']}, total "
                      f"{creadas[0]['total']})")

            # Se deja al cliente limpio para la parte del mostrador,
            # que comprueba que NO llegue a crear ninguna.
            # La membresia primero: facturas la referencia, y
            # borrarla al reves falla por la clave foranea.
            with app.app_context(), obtener_cursor(commit=True) as cursor:
                cursor.execute(
                    "SELECT id_factura FROM membresias WHERE id_cliente = %s",
                    (sin_membresias,))
                facturas = [f["id_factura"] for f in cursor.fetchall()]
                cursor.execute("DELETE FROM bitacora WHERE entidad = "
                               "'MEMBRESIA' AND id_entidad IN (SELECT "
                               "id_membresia FROM membresias WHERE "
                               "id_cliente = %s)", (sin_membresias,))
                cursor.execute("DELETE FROM membresias WHERE id_cliente = %s",
                               (sin_membresias,))
                if facturas:
                    cursor.execute("DELETE FROM facturas WHERE id_factura = "
                                   "ANY(%s) AND es_carga_historica",
                                   (facturas,))

            # Y en la ficha de un cliente que todavia no existe, la
            # tarjeta no se dibuja. El enlace del formulario necesita
            # un id; sin cliente, la pantalla de crear clientes
            # reventaba con un 500 y quedaba inservible.
            r = cliente.get("/clientes/nuevo")
            if r.status_code not in (200, 302):
                fallas.append(f"/clientes/nuevo devolvio {r.status_code}")
            elif r.status_code == 200 and BOTON in r.get_data(as_text=True):
                fallas.append("la tarjeta de membresias se dibuja en la "
                              "ficha de un cliente que no existe")
            else:
                print("cliente nuevo: la tarjeta no se dibuja")

            # El mostrador no lo ve.
            sesion(cliente, id_empleado, ROL_MOSTRADOR)
            r = cliente.get(f"/clientes/{sin_membresias}")
            # La ficha TIENE que abrirle: el mostrador edita clientes.
            # Si esto fuera un 404, la comprobacion de abajo pasaria
            # sola y no probaria nada.
            if r.status_code != 200:
                fallas.append(f"la ficha no abre para el mostrador "
                              f"({r.status_code}): no se probo nada")
            elif BOTON in r.get_data(as_text=True):
                fallas.append("el mostrador ve el boton de cargar membresias "
                              "pasadas")
            else:
                print("mostrador: la ficha abre y el boton no esta")

            # Y aunque mande el POST a mano, no pasa.
            token = token_de(cliente, ["/cobrar/", "/cobrar", "/clientes/"])
            if token is None:
                fallas.append("no se pudo obtener un token; el permiso no "
                              "se ejercio")
            else:
                hoy = date.today()
                r = cliente.post(
                    f"/clientes/{sin_membresias}/membresias/historica",
                    data={"csrf_token": token, "id_plan": "1",
                          "fecha_inicio": (hoy - timedelta(days=30)).isoformat(),
                          "fecha_fin": hoy.isoformat(),
                          "nota_historica": "intento del mostrador"})
                # Un 400 no sirve como prueba del permiso: puede ser el
                # CSRF o la validacion, y lo segundo significa que la
                # peticion ENTRO. El mensaje no adivina la causa.
                if r.status_code != 302:
                    fallas.append(
                        f"el POST del mostrador devolvio {r.status_code} en "
                        "vez de devolverlo al panel: no se lo rechazo por "
                        "permisos")
                else:
                    print("mostrador: el POST a mano tampoco pasa")

                with app.app_context(), obtener_cursor() as cursor:
                    cursor.execute(
                        "SELECT count(*) AS n FROM membresias "
                        " WHERE id_cliente = %s", (sin_membresias,))
                    if cursor.fetchone()["n"]:
                        fallas.append("el mostrador llego a crear la "
                                      "membresia")
    finally:
        if creado is not None:
            with app.app_context(), obtener_cursor(commit=True) as cursor:
                cursor.execute("DELETE FROM clientes WHERE id_cliente = %s",
                               (creado,))

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("la carga de membresias pasadas vive en la ficha y es solo del admin")


if __name__ == "__main__":
    main()
