"""Comprueba la corrección a mano de la fecha de inicio de una membresía.

Por que esta prueba existe
--------------------------
La venta se registra cuando se cobra, pero la vigencia no siempre
empieza ese dia: alguien llega con un plan de tres meses comprado hace
dos. El administrador corrige la fecha a mano.

Tres cosas tienen que cumplirse, y las tres se rompen distinto:

1. Que la membresia conserve lo que duraba. Si el fin se recalculara
   desde el plan, siete pases del dia (una membresia con ventana de
   siete dias) quedarian con ventana de uno, y el socio perderia seis
   dias pagados sin que nadie se entere.

2. Que clientes.vigente_hasta se refresque. Esa columna es un cache de
   membresias: sin refrescarla, la ficha sigue mostrando la fecha vieja
   y el pase del torniquete se decide con el dato equivocado.

3. Que solo el administrador pueda. Mueve el acceso de una persona sin
   que medie una venta.

Uso:  python -m pruebas.mover_membresia   (con el servidor levantado)
"""
import os
import re
import sys
from datetime import date, timedelta

import requests

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.services.membresia_service import MembresiaService  # noqa: E402
from app.services.validaciones import ErrorValidacion  # noqa: E402

BASE = f"http://127.0.0.1:{os.environ.get('E2E_PUERTO', '5055')}"


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                """SELECT m.id_membresia, m.id_cliente, m.fecha_inicio,
                          m.fecha_fin
                     FROM membresias m
                    WHERE m.estado = 'ACTIVA'
                 ORDER BY m.id_membresia DESC LIMIT 1""")
            m = cursor.fetchone()
            if m is None:
                print("no hay membresias activas; nada que probar")
                sys.exit(0)
            id_m, id_cliente = m["id_membresia"], m["id_cliente"]
            duracion = m["fecha_fin"] - m["fecha_inicio"]
            cursor.execute(
                "SELECT id_empleado FROM empleados WHERE rol = 'ADMIN' "
                " AND activo LIMIT 1")
            id_admin = cursor.fetchone()["id_empleado"]

        servicio = MembresiaService()
        nuevo_inicio = date.today() - timedelta(days=60)

        movida = servicio.cambiar_inicio(id_m, nuevo_inicio, id_admin)
        print(f"membresia {id_m}: {m['fecha_inicio']} -> "
              f"{movida['fecha_inicio']} (fin {movida['fecha_fin']})")

        # 1. Conserva lo que duraba.
        if movida["fecha_inicio"] != nuevo_inicio:
            fallas.append("no quedo en la fecha pedida")
        if movida["fecha_fin"] - movida["fecha_inicio"] != duracion:
            fallas.append(
                f"la duracion cambio: era {duracion.days} dias y quedo en "
                f"{(movida['fecha_fin'] - movida['fecha_inicio']).days}")

        # 2. El cache del cliente se refresca.
        with obtener_cursor() as cursor:
            cursor.execute("SELECT vigente_hasta FROM clientes "
                           " WHERE id_cliente = %s", (id_cliente,))
            cache = cursor.fetchone()["vigente_hasta"]
            cursor.execute(
                """SELECT MAX(fecha_fin) AS real FROM membresias
                    WHERE id_cliente = %s AND estado = 'ACTIVA'""",
                (id_cliente,))
            real = cursor.fetchone()["real"]
        if cache != real:
            fallas.append(f"vigente_hasta quedo en {cache} y deberia ser "
                          f"{real}: el cache no se refresco")
        else:
            print(f"vigente_hasta refrescado a {cache}")

        # 3. Queda anotado en la bitacora.
        with obtener_cursor() as cursor:
            cursor.execute(
                """SELECT count(*) AS n FROM bitacora
                    WHERE accion = 'MEMBRESIA_FECHA_CAMBIADA'
                      AND entidad = 'MEMBRESIA' AND id_entidad = %s""",
                (id_m,))
            if cursor.fetchone()["n"] == 0:
                fallas.append("el cambio no quedo en la bitacora")
            else:
                print("anotado en la bitacora")

        # 4. Una fecha disparatada se rechaza con un mensaje.
        try:
            servicio.cambiar_inicio(id_m, "1999-01-01", id_admin)
            fallas.append("acepto una fecha de hace 27 anios")
        except ErrorValidacion:
            print("una fecha disparatada se rechaza")
        try:
            servicio.cambiar_inicio(id_m, "no es fecha", id_admin)
            fallas.append("acepto un texto que no es una fecha")
        except ErrorValidacion:
            print("un texto que no es fecha se rechaza")

        # Se deja como estaba.
        servicio.cambiar_inicio(id_m, m["fecha_inicio"], id_admin)

    # 5. Un empleado que no es administrador no puede.
    #
    # Se crea uno a proposito en vez de buscar alguno que exista. La
    # primera version lo buscaba, no habia ninguno, y la prueba decia
    # "no hay con quien probar" y seguia en verde: justo la parte que
    # el usuario pidio quedaba sin comprobar.
    with app.app_context():
        usuario, clave, id_temporal = _crear_vendedor_temporal()
    try:
        fila = {"usuario": usuario}
        s = requests.Session()
        html = s.get(f"{BASE}/login").text
        tok = re.search(r'name="csrf_token" value="([^"]+)"', html)
        s.post(f"{BASE}/login", data={
            "usuario": fila["usuario"],
            "password": clave,
            "csrf_token": tok.group(1) if tok else ""})
        # El token de CSRF va por sesion: el de la pantalla de ingreso
        # ya no sirve una vez dentro. Sin esto la peticion muere en un
        # 400 y la prueba pasaria sin haber tocado nunca el permiso.
        dentro = s.get(f"{BASE}/clientes/{id_cliente}").text
        tok2 = re.search(r'name="csrf_token" value="([^"]+)"', dentro)
        r = s.post(
            f"{BASE}/clientes/{id_cliente}/membresias/{id_m}/inicio",
            data={"fecha_inicio": "2026-01-01",
                  "csrf_token": tok2.group(1) if tok2 else ""},
            allow_redirects=False)
        with app.app_context():
            with obtener_cursor() as cursor:
                cursor.execute("SELECT fecha_inicio FROM membresias "
                               " WHERE id_membresia = %s", (id_m,))
                sigue = cursor.fetchone()["fecha_inicio"]
        if sigue == date(2026, 1, 1):
            fallas.append("un empleado que no es administrador movio la "
                          "fecha")
        elif r.status_code not in (302, 303):
            fallas.append(f"se esperaba una redireccion y vino "
                          f"HTTP {r.status_code}")
        else:
            print("un empleado no-administrador no puede moverla")
    finally:
        with app.app_context():
            with obtener_cursor(commit=True) as cursor:
                # Se desactiva, no se borra: si llego a escribir en la
                # bitacora, borrarlo exigiria borrar esos registros, y
                # una auditoria que se puede borrar para que cuadre una
                # prueba no es una auditoria.
                cursor.execute("UPDATE empleados SET activo = FALSE, "
                               "       usuario = usuario || '_borrado' "
                               " WHERE id_empleado = %s", (id_temporal,))
                # Y la membresia vuelve como estaba, pase lo que pase.
                cursor.execute("UPDATE membresias SET fecha_inicio = %s, "
                               "       fecha_fin = %s "
                               " WHERE id_membresia = %s",
                               (m["fecha_inicio"], m["fecha_fin"], id_m))

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print("mover la fecha de inicio funciona y queda registrado")


def _crear_vendedor_temporal():
    """Un vendedor de usar y tirar, para probar que NO pueda."""
    import bcrypt

    usuario = "prueba_vendedor_" + os.urandom(2).hex()
    clave = "Prueba12345"
    hash_clave = bcrypt.hashpw(clave.encode(), bcrypt.gensalt()).decode()
    with obtener_cursor(commit=True) as cursor:
        cursor.execute(
            """INSERT INTO empleados (nombre, apellido, usuario,
                                      password_hash, rol, activo)
               VALUES ('Prueba', 'Vendedor', %s, %s, 'VENDEDOR', TRUE)
            RETURNING id_empleado""",
            (usuario, hash_clave))
        return usuario, clave, cursor.fetchone()["id_empleado"]


if __name__ == "__main__":
    main()
