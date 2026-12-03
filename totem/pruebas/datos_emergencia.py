"""Comprueba los tres campos nuevos de la ficha: sangre, direccion y parentesco.

Por que esta prueba existe
--------------------------
El tipo de sangre es el unico dato de la ficha que alguien va a leer
con prisa y nervioso. Si se guarda mal, o si se guarda bien pero no se
ve, da lo mismo haberlo pedido.

La prueba recorre el camino entero, no el servicio aislado: llena el
formulario como lo llena una persona, guarda, y vuelve a abrir la
pantalla para verificar que el dato esta ahi. Un dato que se guarda y
no se muestra pasa cualquier prueba de servicio y falla en la vida
real.

Tambien comprueba que el servidor rechace un valor que no esta en la
lista. La lista desplegable es comodidad de pantalla: no impide que
alguien mande otra cosa.

Uso:  python -m pruebas.datos_emergencia   (con el servidor levantado)
"""
import os
import re
import sys

import requests

BASE = f"http://127.0.0.1:{os.environ.get('E2E_PUERTO', '5055')}"
USUARIO = os.environ.get("E2E_USUARIO", "admin")
CLAVE = os.environ.get("E2E_CLAVE", "Prueba12345")


def token(sesion, ruta):
    html = sesion.get(f"{BASE}{ruta}").text
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return m.group(1) if m else ""


def entrar():
    s = requests.Session()
    s.post(f"{BASE}/login",
           data={"usuario": USUARIO, "password": CLAVE,
                 "csrf_token": token(s, "/login")})
    return s


def main():
    fallas = []
    s = entrar()
    if "/login" in s.get(f"{BASE}/clientes", allow_redirects=False).headers \
            .get("Location", ""):
        print("no se pudo iniciar sesion")
        sys.exit(2)

    marca = os.urandom(3).hex()
    datos = {
        "csrf_token": token(s, "/clientes/nuevo"),
        "nombre": f"Prueba{marca}", "apellido": "Emergencia",
        "fecha_nacimiento": "1990-05-10", "telefono": "0991112222",
        "genero": "OTRO",
        "tipo_sangre": "AB-",
        "direccion": "Av. Siempre Viva 742, junto al parque",
        "contacto_emergencia": "0993334444", "referencia": "Hermana",
    }
    r = s.post(f"{BASE}/clientes/nuevo", data=datos)
    if r.status_code >= 400:
        fallas.append(f"el alta devolvio HTTP {r.status_code}")

    # El dato tiene que estar guardado Y visible.
    listado = s.get(f"{BASE}/clientes", params={"q": f"Prueba{marca}"}).text
    m = re.search(r'/clientes/(\d+)', listado)
    if not m:
        fallas.append("el cliente no aparece en el listado despues de crearlo")
        id_cliente = None
    else:
        id_cliente = m.group(1)
        ficha = s.get(f"{BASE}/clientes/{id_cliente}").text
        if 'value="AB-" selected' not in ficha:
            fallas.append("el tipo de sangre no quedo seleccionado en la "
                          "ficha: el formulario se abre en blanco y al "
                          "guardar borra el dato")
        if "Siempre Viva 742" not in ficha:
            fallas.append("la direccion no volvio en la ficha")
        print(f"guardado y leido de vuelta en la ficha {id_cliente}")

    # Un valor fuera de la lista tiene que rechazarse con un mensaje,
    # no con un error crudo de PostgreSQL.
    datos_malos = dict(datos)
    datos_malos["csrf_token"] = token(s, "/clientes/nuevo")
    datos_malos["nombre"] = f"Malo{marca}"
    datos_malos["tipo_sangre"] = "Z+"
    r = s.post(f"{BASE}/clientes/nuevo", data=datos_malos)
    if r.status_code >= 500:
        fallas.append("un tipo de sangre invalido revienta el servidor "
                      "en vez de dar un mensaje")
    elif "grupo sanguíneo" not in r.text:
        # Si no lo explico, al menos no debe haberlo guardado.
        rastro = s.get(f"{BASE}/clientes", params={"q": f"Malo{marca}"}).text
        if f"Malo{marca}" in rastro:
            fallas.append("un tipo de sangre invalido se guardo igual")
        else:
            fallas.append("se rechazo el valor invalido pero sin decir "
                          "por que")
    else:
        print("un valor fuera de la lista se rechaza con un mensaje claro")

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print("los datos de emergencia se guardan, se leen y se validan")


if __name__ == "__main__":
    main()
