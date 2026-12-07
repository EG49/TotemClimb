"""El aviso de fallo sale, y sale sin credenciales dentro.

Por que esta prueba existe
--------------------------
El correo lleva pegadas las ultimas lineas del journal, y ahi aparece
la cadena de conexion de la base. Esa cadena trae la contrasena. Un
aviso de fallo que manda la contrasena de la base por correo es peor
que el fallo que venia a avisar: el fallo se arregla, una contrasena
que paso por el correo de alguien hay que cambiarla.

Tambien comprueba lo obvio, que es lo que suele faltar: que el aviso
se arme sin la base levantada. El respaldo puede estar fallando
JUSTAMENTE porque la base no responde, y un aviso que necesita la
base para contar que la base fallo no sirve de nada.

Uso:  python -m pruebas.aviso_de_fallo
"""
import sys
import types
from unittest import mock

sys.path.insert(0, ".")

# Cada entrada es (linea que aparece en el journal, el trozo que NO
# puede salir). Se escribe el secreto a mano en vez de deducirlo
# partiendo la cadena: deducirlo daba '5432/totem' —el puerto y el
# nombre de la base— y la prueba fallaba por algo que no es secreto.
# El mismo error de siempre: una regla lista que acierta casi
# siempre es peor que un dato escrito.
SECRETOS = [
    ("postgresql://totem:ClaveSuperSecreta123@localhost:5432/totem",
     "ClaveSuperSecreta123"),
    ("MAIL_PASSWORD=re_abc123_claveDelCorreo", "re_abc123_claveDelCorreo"),
    ("SRI_P12_CLAVE: miClaveDelCertificado", "miClaveDelCertificado"),
    ("api_key=sk_live_0123456789", "sk_live_0123456789"),
]

JOURNAL_FALSO = """\
2026-12-07T03:14:01-0500 totem python[256271]: Respaldando totem...
2026-12-07T03:14:01-0500 totem python[256271]: DATABASE_URL=%s
2026-12-07T03:14:01-0500 totem python[256271]: %s
2026-12-07T03:14:01-0500 totem python[256271]: %s
2026-12-07T03:14:01-0500 totem python[256271]: %s
2026-12-07T03:14:01-0500 totem systemd[1]: Failed with result 'exit-code'.
""" % tuple(linea for linea, _ in SECRETOS)


def main():
    from scripts import avisar_fallo

    fallas = []

    # Ajustes de mentira: la prueba no manda nada de verdad.
    ajustes = {
        "servidor": "smtp.resend.com", "puerto": 587,
        "usuario": "resend", "password": "re_abc123_claveDelCorreo",
        "remitente": "avisos@totemclimb.com", "nombre": "Totem",
        "tls": True, "avisos": "evans@ejemplo.com",
    }

    with mock.patch.object(avisar_fallo, "_ajustes", lambda: ajustes), \
         mock.patch.object(avisar_fallo, "_registro",
                           lambda u: JOURNAL_FALSO), \
         mock.patch.object(avisar_fallo, "_estado",
                           lambda u: "Result=exit-code\nExecMainStatus=1"):
        mensaje = avisar_fallo.armar("totem-respaldo.service")
        cuerpo = mensaje.get_content()

    print(f"asunto: {mensaje['Subject']}")
    print(f"para:   {mensaje['To']}")

    # 1. Ninguna credencial completa puede aparecer.
    for linea, secreto in SECRETOS:
        if secreto in cuerpo:
            fallas.append(f"el correo lleva dentro: {secreto!r}")
    if not fallas:
        print(f"ninguna de las {len(SECRETOS)} credenciales salio en el correo")

    # 2. Pero el correo SI tiene que servir para algo. Si se tapara
    #    todo, no habria filtracion y tampoco informacion: pasaria la
    #    prueba sin cumplir su proposito.
    utiles = ["totem-respaldo.service", "Failed with result", "03:14:01"]
    faltan = [u for u in utiles if u not in cuerpo]
    if faltan:
        fallas.append(f"el correo tapo cosas que hacen falta: {faltan}")
    else:
        print("y conserva lo que hace falta para entender el fallo")

    # 3. Sin destinatario no se adivina: se dice y se falla.
    sin_destino = dict(ajustes, avisos=None)
    with mock.patch.object(avisar_fallo, "_ajustes", lambda: sin_destino), \
         mock.patch.object(sys, "argv", ["avisar_fallo", "x.service"]):
        codigo = avisar_fallo.main()
    if codigo == 0:
        fallas.append("sin CORREO_AVISOS no fallo: el aviso se iria a "
                      "ninguna parte creyendo que aviso")
    else:
        print(f"sin CORREO_AVISOS: no adivina, falla ({codigo})")

    # 4. Se arma sin base de datos. Se comprueba de la unica forma
    #    honesta: rompiendo el modulo de la base. Si avisar_fallo lo
    #    importara en algun camino, esto reventaria.
    with mock.patch.dict(sys.modules,
                         {"app.db": types.ModuleType("app.db")}):
        sys.modules["app.db"].obtener_cursor = _explotar
        with mock.patch.object(avisar_fallo, "_ajustes", lambda: ajustes), \
             mock.patch.object(avisar_fallo, "_registro", lambda u: "x"), \
             mock.patch.object(avisar_fallo, "_estado", lambda u: "y"):
            try:
                avisar_fallo.armar("totem-respaldo.service")
                print("se arma sin tocar la base")
            except Exception as e:                   # noqa: BLE001
                fallas.append(f"el aviso toca la base: {e}")

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("el aviso sale, sin credenciales y sin depender de la base")


def _explotar(*a, **k):
    raise AssertionError("el aviso no debe tocar la base")


if __name__ == "__main__":
    main()
