"""Revisa que ninguna pantalla se salga del ancho de un celular.

Por que esta prueba existe
--------------------------
En /empleados la tabla "Eficiencia de los coaches" medía 499 px dentro
de una ventana de 390 px. Eso no se ve como una tabla cortada: ensancha
el documento entero, y como la barra superior mide el ancho de la
ventana y no el del documento, al desplazarse de lado la barra se queda
corta y la pantalla se ve rota.

La tabla estaba dentro de un <div class="card">, no de un
<div class="card tabla">, que es la clase que lleva overflow-x. Ese
detalle no se nota leyendo la plantilla. Mirar la pantalla sí lo
encuentra, y medirla lo encuentra siempre.

La prueba recorre las rutas sola, en lugar de comparar contra una lista
de páginas conocidas: una lista escrita a mano se queda vieja en cuanto
alguien agrega una pantalla, y una revisión que no puede fallar no es
una revisión.

Uso:  python -m pruebas.responsive          (con el servidor levantado)
"""
import os
import sys

from playwright.sync_api import sync_playwright

PUERTO = os.environ.get("E2E_PUERTO", "5055")
BASE = f"http://127.0.0.1:{PUERTO}"
USUARIO = os.environ.get("E2E_USUARIO", "admin")
CLAVE = os.environ.get("E2E_CLAVE", "Prueba12345")

# Celular angosto de gama baja. Si entra aquí, entra en todos.
ANCHO = 360
ALTO = 780

# Margen de un par de píxeles: los bordes redondeados y las sombras
# devuelven fracciones de píxel que no son un desborde real.
TOLERANCIA = 2

MEDIR = """() => ({
    documento: document.documentElement.scrollWidth,
    ventana: window.innerWidth,
    culpables: [...document.querySelectorAll('body *')]
      .filter(e => e.getBoundingClientRect().right > window.innerWidth + 2)
      .map(e => {
          const clases = (e.className || '').toString()
              .split(' ').filter(Boolean).join('.');
          return e.tagName.toLowerCase() + (clases ? '.' + clases : '');
      })
      .filter((v, i, a) => a.indexOf(v) === i)
      .slice(0, 4)
})"""


def rutas_del_menu(pagina):
    """Saca las rutas del propio menú lateral, no de una lista escrita."""
    pagina.goto(f"{BASE}/")
    enlaces = pagina.eval_on_selector_all(
        ".sidebar a.nav-item",
        "els => els.map(e => new URL(e.href).pathname)")
    # Las pantallas de alta no están en el menú y también se revisan.
    extras = ["/empleados/nuevo", "/clientes/nuevo", "/posibles/nuevo"]
    vistas = []
    for r in list(enlaces) + extras:
        if r not in vistas:
            vistas.append(r)
    return vistas


def barra_no_crece(pagina):
    """La barra superior no debe engordar cuando la pagina es corta.

    .app es un grid con min-height:100vh. Cuando el contenido es mas
    corto que la pantalla, el sobrante se reparte entre las filas
    automaticas y la barra se lleva su parte: con un solo empleado en
    pantalla crecia de 62 px a mas de 200.

    La prueba vacia main a proposito en vez de confiar en que alguna
    pantalla tenga poco contenido. Esa confianza fue justamente lo que
    escondio el defecto: en la base de desarrollo todas las pantallas
    tenian datos de sobra, y en el gimnasio recien instalado no.
    """
    pagina.goto(f"{BASE}/")
    normal = pagina.evaluate(
        "() => Math.round(document.querySelector('.barra-movil')"
        ".getBoundingClientRect().height)")
    pagina.evaluate(
        "() => { document.querySelector('main').innerHTML = "
        "'<p>pagina corta a proposito</p>'; }")
    pagina.wait_for_timeout(150)
    corta = pagina.evaluate(
        "() => Math.round(document.querySelector('.barra-movil')"
        ".getBoundingClientRect().height)")
    print(f"\nbarra superior: {normal} px con la pagina llena, "
          f"{corta} px con la pagina corta")
    if corta > normal + TOLERANCIA:
        return (f"la barra superior crece de {normal} a {corta} px cuando "
                "la pagina es corta. Falta grid-template-rows:auto 1fr "
                "en .app dentro de @media (max-width:900px)")
    return None


def entrar(pagina):
    pagina.goto(f"{BASE}/login")
    if pagina.locator('input[name="usuario"]').count():
        pagina.fill('input[name="usuario"]', USUARIO)
        pagina.fill('input[name="password"]', CLAVE)
        pagina.click('button[type="submit"]')
        pagina.wait_for_load_state("networkidle")
    if "/login" in pagina.url:
        print("no se pudo iniciar sesion; revise E2E_USUARIO y E2E_CLAVE")
        sys.exit(2)


def main():
    fallas = []
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        contexto = navegador.new_context(
            viewport={"width": ANCHO, "height": ALTO})
        pagina = contexto.new_page()
        entrar(pagina)
        rutas = rutas_del_menu(pagina)
        print(f"revisando {len(rutas)} pantallas a {ANCHO} px de ancho\n")
        for ruta in rutas:
            respuesta = pagina.goto(f"{BASE}{ruta}")
            if respuesta.status >= 400:
                print(f"  {ruta:26} HTTP {respuesta.status}")
                fallas.append((ruta, f"HTTP {respuesta.status}"))
                continue
            pagina.wait_for_load_state("networkidle")
            m = pagina.evaluate(MEDIR)
            exceso = m["documento"] - m["ventana"]
            if exceso > TOLERANCIA:
                quienes = ", ".join(m["culpables"]) or "(no identificado)"
                print(f"  {ruta:26} SE SALE {exceso} px  <- {quienes}")
                fallas.append((ruta, quienes))
            else:
                print(f"  {ruta:26} ok")

        problema = barra_no_crece(pagina)
        if problema:
            fallas.append(("barra superior", problema))
        navegador.close()

    print()
    if fallas:
        print(f"{len(fallas)} problema(s) en pantalla de celular:")
        for ruta, motivo in fallas:
            print(f"  {ruta}: {motivo}")
        # El consejo solo si viene al caso: un remedio que no aplica
        # manda a buscar el problema donde no esta.
        if any(ruta != "barra superior" for ruta, _ in fallas):
            print("\nUna tabla ancha va envuelta en <div class=\"tabla-ancha\">,")
            print("para que el desplazamiento quede dentro de la tabla y no")
            print("ensanche la pagina.")
        sys.exit(1)
    print("todas las pantallas entran en un celular")


if __name__ == "__main__":
    main()
