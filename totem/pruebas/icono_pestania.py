"""El icono de la pestaña esta en todas las paginas y se sirve.

Por que esta prueba existe
--------------------------
Hay dos <head> en el sistema: el de base.html y el de login.html,
que no hereda de base. Un favicon puesto solo en base deja sin icono
justo a la primera pantalla que ve todo el mundo.

Y no alcanza con que la etiqueta este escrita: si el archivo no esta
donde dice, el navegador muestra el icono generico y la pagina se ve
perfecta. Por eso la prueba sigue cada enlace y comprueba que
responda y que sea una imagen.

Tambien comprueba que el .ico traiga el tamano de 16, que es el que
usa la pestaña de verdad. Un .ico de solo 32 px funciona, pero el
navegador lo reduce solo y se ve peor que el dibujo hecho para 16.

Uso:  python -m pruebas.icono_pestania
"""
import re
import sys

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402

PAGINAS = [
    ("/login", "sin sesión"),
    ("/", "con sesión"),
]


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor() as cursor:
            cursor.execute("SELECT id_empleado FROM empleados "
                           " ORDER BY id_empleado LIMIT 1")
            id_empleado = cursor.fetchone()["id_empleado"]

    # Un cliente SIN sesion para el login y otro CON sesion para el
    # panel. Con una sola sesion puesta, /login redirige al panel y la
    # prueba miraba el panel dos veces creyendo que miraba el login:
    # habria pasado igual con el login sin icono. Comprobado quitando
    # el include, que es como se descubrio.
    sesiones = {}
    sesiones["sin sesión"] = app.test_client()
    con = app.test_client()
    with con.session_transaction() as s:
        s["id_empleado"] = id_empleado
        s["nombre"] = "Prueba"
        s["rol"] = "ADMIN"
    sesiones["con sesión"] = con

    enlaces_vistos = set()
    if True:
        for ruta, etiqueta in PAGINAS:
            cliente = sesiones[etiqueta]
            # Sin follow_redirects: si /login redirigiera, se sabe.
            r = cliente.get(ruta, follow_redirects=(etiqueta == "con sesión"))
            if r.status_code != 200:
                fallas.append(f"{ruta} devolvio {r.status_code}")
                continue
            cuerpo = r.get_data(as_text=True)
            enlaces = re.findall(r'rel="(?:icon|apple-touch-icon)"[^>]*'
                                 r'href="([^"]+)"', cuerpo)
            if not enlaces:
                fallas.append(f"{ruta} ({etiqueta}) no declara ningun icono")
                continue
            print(f"{ruta:10} ({etiqueta}): {len(enlaces)} iconos declarados")
            enlaces_vistos.update(enlaces)

        # Cada archivo tiene que existir de verdad. Una etiqueta que
        # apunta a un archivo que no esta se ve igual de bien en el
        # codigo y el navegador muestra el icono generico.
        for enlace in sorted(enlaces_vistos):
            r = cliente.get(enlace)
            tipo = r.headers.get("Content-Type", "")
            nombre = enlace.split("/")[-1].split("?")[0]
            if r.status_code != 200:
                fallas.append(f"{nombre} devolvio {r.status_code}: la "
                              "etiqueta apunta a un archivo que no esta")
            elif "image" not in tipo:
                fallas.append(f"{nombre} no se sirve como imagen ({tipo})")
            else:
                print(f"   {nombre:24} {r.status_code} {tipo}")

    # El .ico tiene que traer el 16, que es el de la pestaña.
    try:
        from PIL import Image
        with Image.open("app/static/img/favicon.ico") as ico:
            tamanios = sorted(ico.info.get("sizes", []))
        if (16, 16) not in tamanios:
            fallas.append(f"el .ico no trae el tamano de 16: {tamanios}")
        else:
            print(f"   favicon.ico trae {tamanios}")
    except FileNotFoundError:
        fallas.append("no existe app/static/img/favicon.ico")

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("el icono esta en las dos clases de pagina y los archivos existen")


if __name__ == "__main__":
    main()
