"""La ventana de membresias abre, y solo para el administrador.

Por que esta prueba existe
--------------------------
Mover la vigencia de una persona y registrar vigencias pasadas son dos
cosas que dan acceso sin que medie una venta. Si las puede hacer quien
atiende el mostrador, el control no existe.

Una prueba anterior de permisos se saltaba sola porque en la base no
habia ningun empleado que no fuera admin, y una prueba que se salta
sola pasa siempre. Aca el rol se arma en la sesion, que es de donde
lo lee el sistema, asi que no depende de que la base tenga el empleado
conveniente.

Tambien abre la pantalla de verdad en vez de llamar a la consulta:
la plantilla puede romperse sola —un campo que no existe, una fecha
sin formato— y la consulta seguiria estando bien.

Uso:  python -m pruebas.pantalla_membresias
"""
import re
import sys

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402

ROL_ADMIN = "ADMIN"
ROL_MOSTRADOR = "EMPLEADO"


def _token_de(cliente):
    """Un csrf_token valido para esta sesion.

    Se saca de una pantalla que el rol en cuestion si puede abrir. Un
    token inventado, o el de la pantalla de login, no sirve: el POST
    muere en el CSRF y nunca se ejerce lo que se queria probar.
    """
    for ruta in ("/cobrar/", "/cobrar", "/clientes/", "/"):
        respuesta = cliente.get(ruta)
        if respuesta.status_code != 200:
            continue
        hallado = re.search(
            r'name="csrf_token"[^>]*value="([^"]+)"',
            respuesta.get_data(as_text=True))
        if hallado:
            return hallado.group(1)
    return None


def sesion(cliente, id_empleado, rol):
    with cliente.session_transaction() as s:
        s["id_empleado"] = id_empleado
        s["nombre"] = "Prueba"
        s["rol"] = rol


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor() as cursor:
            cursor.execute("SELECT id_empleado FROM empleados "
                           " ORDER BY id_empleado LIMIT 1")
            id_empleado = cursor.fetchone()["id_empleado"]

    with app.test_request_context():
        from flask import url_for
        destino_panel = url_for("main.panel")

    rutas = ["/membresias/", "/membresias/?estado=historicas",
             "/membresias/?estado=vencidas", "/membresias/?estado=todas"]

    with app.test_client() as cliente:
        sesion(cliente, id_empleado, ROL_ADMIN)
        for ruta in rutas:
            r = cliente.get(ruta)
            if r.status_code != 200:
                fallas.append(f"{ruta} devolvio {r.status_code} al admin")
                continue
            cuerpo = r.get_data(as_text=True)
            if "Vigencia cobrada fuera del sistema" not in cuerpo:
                fallas.append(f"{ruta} no trae el formulario de carga")
        if not fallas:
            print(f"admin: las {len(rutas)} vistas abren")

    with app.test_client() as cliente:
        sesion(cliente, id_empleado, ROL_MOSTRADOR)
        r = cliente.get("/membresias/")
        if r.status_code == 200:
            fallas.append("el mostrador entro a la ventana de membresias")
        else:
            print(f"mostrador: no entra ({r.status_code})")

        # Con token valido, sacado de una pantalla que el mostrador SI
        # puede ver.
        #
        # Sin esto la prueba pasaba por la razon equivocada: el POST
        # moria en el CSRF con un 400 y nunca llegaba al control de
        # permisos. Habria seguido pasando con el decorador borrado.
        token = _token_de(cliente)
        if token is None:
            fallas.append("no se pudo obtener un token; el control de "
                          "permisos no se ejercio")
        else:
            for ruta, datos in [
                ("/membresias/historica", {"id_cliente": "1"}),
                ("/membresias/1/inicio", {"fecha_inicio": "2026-01-01"}),
            ]:
                datos["csrf_token"] = token
                r = cliente.post(ruta, data=datos)
                # Un 400 puede ser el CSRF o puede ser la validacion
                # del formulario, y la diferencia importa: lo segundo
                # significa que la peticion ENTRO a la vista, o sea que
                # el control de permisos no actuo. Como desde aca no se
                # distingue, el mensaje no adivina la causa: dice lo
                # unico que se sabe. Un mensaje que nombra el remedio
                # equivocado es peor que no decir nada.
                if r.status_code != 302:
                    fallas.append(
                        f"{ruta} devolvio {r.status_code} al mostrador en vez "
                        "de devolverlo al panel: no se lo rechazo por "
                        "permisos")
                elif (r.headers.get("Location") or "") != destino_panel:
                    fallas.append(
                        f"{ruta} rechazo al mostrador pero lo mando a "
                        f"{r.headers.get('Location')}, no al panel")
                else:
                    print(f"mostrador: rechazado en {ruta} y devuelto al panel")

    with app.test_client() as cliente:
        r = cliente.get("/membresias/")
        if r.status_code == 200:
            fallas.append("sin sesion se entro a la ventana de membresias")
        else:
            print(f"sin sesion: no entra ({r.status_code})")

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("la ventana abre para el admin y nadie mas la toca")


if __name__ == "__main__":
    main()
