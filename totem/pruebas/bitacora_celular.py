"""Comprueba que la bitácora se lea en el celular sin abrir cada fila.

Por que esta prueba existe
--------------------------
En el celular las tablas se resumen en su primera celda y el resto se
esconde detras de una flecha. Para casi todas las pantallas alcanza,
porque esa primera celda es el nombre de algo.

En la bitacora la primera columna es la fecha, asi que cada fila decia
unicamente "04/12/2026 19:32". Para una pantalla cuyo proposito es "que
hizo cada empleado y cuando", mostrar solo el cuando obliga a abrir
fila por fila para encontrar cualquier cosa.

Ahora una tabla puede pedir que una columna se vea sin desplegar, con
data-resumen en su <th>. La prueba comprueba las dos mitades: que en la
bitacora se vean la accion y el empleado, y que las demas tablas sigan
igual, porque una regla general cambiada sin querer se nota tarde.

Uso:  python -m pruebas.bitacora_celular   (con el servidor levantado)
"""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{os.environ.get('E2E_PUERTO', '5055')}"
USUARIO = os.environ.get("E2E_USUARIO", "admin")
CLAVE = os.environ.get("E2E_CLAVE", "Prueba12345")

ANCHO = 390
ALTO = 800


def main():
    fallas = []
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        contexto = navegador.new_context(viewport={"width": ANCHO,
                                                   "height": ALTO})
        pagina = contexto.new_page()
        errores = []
        pagina.on("pageerror", lambda e: errores.append(str(e)))

        pagina.goto(f"{BASE}/login")
        pagina.fill('input[name="usuario"]', USUARIO)
        pagina.fill('input[name="password"]', CLAVE)
        pagina.click('button[type="submit"]')
        pagina.wait_for_load_state("networkidle")

        pagina.goto(f"{BASE}/bitacora")
        pagina.wait_for_load_state("networkidle")
        pagina.wait_for_timeout(350)

        filas = pagina.eval_on_selector_all("tbody tr", "e => e.length")
        if not filas:
            print("no hay movimientos en la bitacora; nada que probar")
            sys.exit(0)

        cerrada = pagina.eval_on_selector(
            "tbody tr", "e => e.innerText.replace(/\\s+/g,' ').trim()")
        print(f"fila sin desplegar: {cerrada[:70]}")

        # Lo que tiene que verse: mas que la fecha.
        extras = pagina.eval_on_selector_all(
            "tbody tr:first-child .celda-resumen-extra",
            "e => e.map(x => x.innerText.trim())")
        if len(extras) < 2:
            fallas.append(f"solo {len(extras)} columna(s) suben al resumen: "
                          "la fila sigue mostrando poco mas que la fecha")
        else:
            print(f"en el resumen: {', '.join(x[:24] for x in extras)}")
        for x in extras:
            if not x.strip():
                fallas.append("una columna del resumen quedo vacia")

        # Y desplegar tiene que seguir mostrando el resto.
        pagina.click("tbody tr")
        pagina.wait_for_timeout(300)
        abierta = pagina.eval_on_selector(
            "tbody tr", "e => e.innerText.replace(/\\s+/g,' ').trim()")
        if len(abierta) <= len(cerrada):
            fallas.append("al tocar la fila no aparece nada nuevo: el "
                          "despliegue dejo de funcionar")
        else:
            print("desplegar sigue mostrando el detalle")

        # Las demas tablas no se tocan. Una regla general cambiada sin
        # querer se nota tarde y en otra pantalla.
        for ruta in ("/clientes", "/facturas", "/empleados", "/gastos"):
            pagina.goto(f"{BASE}{ruta}")
            pagina.wait_for_load_state("networkidle")
            pagina.wait_for_timeout(250)
            n = pagina.eval_on_selector_all(".celda-resumen-extra",
                                            "e => e.length")
            if n:
                fallas.append(f"{ruta} tiene {n} celdas en el resumen y no "
                              "deberia tener ninguna")
        print("las otras tablas quedaron como estaban")

        if errores:
            fallas.append(f"errores de javascript: {errores[:2]}")
        navegador.close()

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        print("\nUna columna se sube al resumen poniendo data-resumen en su")
        print("<th>. Sin eso, solo la primera celda se ve en el celular.")
        sys.exit(1)
    print("la bitacora se lee en el celular sin abrir cada fila")


if __name__ == "__main__":
    main()
