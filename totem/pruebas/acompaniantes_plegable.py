"""Los campos sueltos de acompañantes viven detrás de una casilla.

Por que esta prueba existe
--------------------------
El camino normal es BUSCAR a la persona, porque la mayoria ya tiene
ficha. Con los cuatro campos sueltos siempre a la vista, lo rapido es
escribir el nombre y seguir, y asi se le abre una ficha nueva a
alguien que ya estaba: la misma persona partida en dos, cada mitad con
su propio historial de vigencias. Eso no se nota el dia que pasa; se
nota meses despues, cuando alguien reclama que pago y no aparece.

Por eso los campos quedan detras de "No esta registrada". El buscador
sigue a la vista; escribir a mano pasa a ser una decision.

Se prueba en el navegador y no leyendo la plantilla porque lo que se
comprueba es comportamiento: que el bloque arranque cerrado, que la
casilla lo abra, y que al cerrarlo se vacien los campos. Una plantilla
puede tener el display:none correcto y el JavaScript roto, y leyendola
las dos cosas se ven bien.

Uso:  python -m pruebas.acompaniantes_plegable   (con el servidor levantado)
"""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{os.environ.get('E2E_PUERTO', '5055')}"
USUARIO = os.environ.get("E2E_USUARIO", "admin")
CLAVE = os.environ.get("E2E_CLAVE", "Prueba12345")

CAMPOS = ["acomp-nombre", "acomp-apellido", "acomp-cedula", "acomp-correo"]


def main():
    fallas = []
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        pagina = navegador.new_context(
            viewport={"width": 1280, "height": 900}).new_page()
        errores = []
        pagina.on("pageerror", lambda e: errores.append(str(e)))

        pagina.goto(f"{BASE}/login")
        pagina.fill('input[name="usuario"]', USUARIO)
        pagina.fill('input[name="password"]', CLAVE)
        pagina.click('button[type="submit"]')
        pagina.wait_for_load_state("networkidle")

        pagina.goto(f"{BASE}/cobrar/")
        pagina.wait_for_load_state("networkidle")

        # Hace falta un plan comprado de a varios para que el bloque
        # de acompañantes aparezca. Se arma por la pantalla, como lo
        # haria un empleado: llamar a la funcion por dentro saltaria
        # justamente el trecho que se quiere comprobar.
        # Se arma por los controles de la pantalla, como lo haria un
        # empleado: elegir el plan en el desplegable, poner 4 y dar
        # Agregar. Llamar a agregarItem() por dentro saltaria el
        # trecho donde podria estar el defecto. Ya paso en este
        # proyecto: una prueba llamaba al servicio directo y el cobro
        # estaba roto en la ruta.
        opcion = pagina.evaluate("""() => {
            const o = [...document.querySelectorAll('#sel-item option')]
                        .find(x => x.value.startsWith('plan|'));
            return o ? {valor: o.value, nombre: o.dataset.nombre} : null;
        }""")
        if not opcion:
            print("no hay planes en el catalogo; nada que probar")
            navegador.close()
            sys.exit(0)

        pagina.select_option("#sel-item", opcion["valor"])
        pagina.fill("#cantidad", "4")
        pagina.click("button:has-text('Agregar')")
        pagina.wait_for_timeout(300)
        print(f"plan en el carrito: 4 x {opcion['nombre']}")

        visible = lambda sel: pagina.is_visible(sel)

        if not visible("#bloque-acompaniantes"):
            fallas.append("comprando 4 del mismo plan no aparecio el bloque "
                          "de acompañantes: no se probo nada")
        else:
            # 1. El buscador se ve; los campos sueltos no.
            if not visible("#buscar-acomp"):
                fallas.append("el buscador de personas no esta a la vista")
            else:
                print("el buscador esta a la vista")
            if visible("#bloque-acomp-nuevo"):
                fallas.append("los campos sueltos estan a la vista sin marcar "
                              "la casilla")
            else:
                print("los campos sueltos arrancan escondidos")

            # 2. La casilla los abre, con la explicacion y el boton.
            pagina.check("#chk-acomp-nuevo")
            pagina.wait_for_timeout(150)
            if not visible("#bloque-acomp-nuevo"):
                fallas.append("marcando la casilla los campos no aparecieron")
            else:
                texto = pagina.inner_text("#bloque-acomp-nuevo")
                if "torniquete" not in texto:
                    fallas.append("el bloque no explica para que sirve")
                if "Agregar sin registrar" not in texto:
                    fallas.append("el boton de agregar no quedo dentro del "
                                  "bloque")
                faltan = [c for c in CAMPOS if not visible(f"#{c}")]
                if faltan:
                    fallas.append(f"no se ven los campos: {faltan}")
                if not fallas:
                    print("la casilla abre los campos, la explicacion "
                          "y el boton")

            # 3. Al cerrarla se vacia lo escrito. Si quedara escrito,
            #    el empleado veria el bloque cerrado y creeria que no
            #    hay nada pendiente, con media persona sin agregar.
            pagina.fill("#acomp-nombre", "Prueba")
            pagina.fill("#acomp-apellido", "Quedo A Medias")
            pagina.uncheck("#chk-acomp-nuevo")
            pagina.wait_for_timeout(150)
            if visible("#bloque-acomp-nuevo"):
                fallas.append("desmarcando la casilla el bloque sigue abierto")
            sucios = [c for c in CAMPOS
                      if pagina.input_value(f"#{c}").strip()]
            if sucios:
                fallas.append(f"al cerrar quedaron escritos: {sucios}")
            else:
                print("al cerrarla se vacian los campos")

        if errores:
            fallas.append(f"errores de JavaScript en la pagina: {errores}")
        navegador.close()

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("los campos sueltos estan detras de la casilla, y el buscador no")


if __name__ == "__main__":
    main()
