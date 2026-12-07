"""Manda un correo cuando un servicio de systemd falla.

Lo llama systemd por OnFailure=, no una persona.

Por que no usa CorreoService
----------------------------
CorreoService vive dentro de la aplicacion: necesita el contexto de
Flask y anota cada envio en la tabla envios_correo. Pero el aviso
tiene que salir JUSTO cuando algo esta roto, y lo roto puede ser la
base. Un aviso que necesita la base para contar que la base fallo no
sirve. Aca se arma el correo con smtplib y nada mas.

Por lo mismo no se guarda en bitacora: el aviso sale, y si el envio
falla queda en el journal del propio servicio de aviso.

Que NO lleva el correo
----------------------
El journal puede traer la cadena de conexion con su contrasena, o la
clave del correo. Se tapan antes de enviar. Un aviso de fallo que
filtra credenciales por correo es peor que el fallo que avisa.

Uso:
    python -m scripts.avisar_fallo totem-respaldo.service
    python -m scripts.avisar_fallo --probar          # manda uno de prueba
"""

import argparse
import re
import smtplib
import socket
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage

from config import Config

TIEMPO_LIMITE = 20
LINEAS_DE_REGISTRO = 30

# Lo que nunca debe salir en el correo. El orden importa: primero lo
# mas especifico.
TAPAR = [
    # postgresql://usuario:clave@host  ->  se tapa solo la clave
    (re.compile(r"(://[^:/\s]+:)([^@\s]+)(@)"), r"\1********\3"),
    (re.compile(r"(?i)(password|clave|secret|token|api[_-]?key)"
                r"(\s*[=:]\s*)(\S+)"), r"\1\2********"),
]


def _tapar(texto: str) -> str:
    for patron, reemplazo in TAPAR:
        texto = patron.sub(reemplazo, texto)
    # Y por si acaso, la contrasena del propio correo, que la conocemos.
    clave = getattr(Config, "MAIL_PASSWORD", None)
    if clave:
        texto = texto.replace(clave, "********")
    return texto


def _registro(unidad: str) -> str:
    """Las ultimas lineas del journal de esa unidad.

    Si journalctl no esta o falla, el correo sale igual sin el
    registro: avisar tarde y sin detalle es mejor que no avisar.
    """
    try:
        salida = subprocess.run(
            ["journalctl", "-u", unidad, "-n", str(LINEAS_DE_REGISTRO),
             "--no-pager", "--output", "short-iso"],
            capture_output=True, text=True, timeout=15)
        if salida.returncode == 0 and salida.stdout.strip():
            return salida.stdout
        return f"(journalctl no devolvio nada: {salida.stderr.strip()[:200]})"
    except Exception as e:                       # noqa: BLE001
        return f"(no se pudo leer el journal: {e})"


def _estado(unidad: str) -> str:
    try:
        salida = subprocess.run(
            ["systemctl", "show", unidad, "--property=Result",
             "--property=ExecMainStatus", "--property=InactiveEnterTimestamp"],
            capture_output=True, text=True, timeout=10)
        return salida.stdout.strip() or "(sin datos)"
    except Exception as e:                       # noqa: BLE001
        return f"(no se pudo consultar: {e})"


def _ajustes() -> dict:
    return {
        "servidor": getattr(Config, "MAIL_SERVIDOR", None),
        "puerto": getattr(Config, "MAIL_PUERTO", None),
        "usuario": getattr(Config, "MAIL_USUARIO", None),
        "password": getattr(Config, "MAIL_PASSWORD", None),
        "remitente": (getattr(Config, "MAIL_REMITENTE", None)
                      or getattr(Config, "MAIL_USUARIO", None)),
        "nombre": getattr(Config, "MAIL_NOMBRE_REMITENTE", None) or "Totem",
        "tls": getattr(Config, "MAIL_TLS", True),
        "avisos": getattr(Config, "CORREO_AVISOS", None),
    }


def armar(unidad: str, prueba: bool = False) -> EmailMessage:
    a = _ajustes()
    maquina = socket.gethostname()
    cuando = datetime.now().strftime("%d/%m/%Y %H:%M")

    if prueba:
        asunto = f"Totem: prueba de avisos ({maquina})"
        encabezado = (
            "Este es un correo de PRUEBA. Nada falló.\n\n"
            "Si le llegó, los avisos de fallo están bien configurados y\n"
            "le va a llegar uno igual cuando un servicio falle de verdad.")
        detalle = ""
    else:
        asunto = f"Totem: falló {unidad}"
        encabezado = (
            f"El servicio {unidad} falló en {maquina}.\n\n"
            "Si es el respaldo, revise que haya espacio en disco y que la\n"
            "base esté levantada, y vuelva a correrlo con:\n\n"
            f"    sudo systemctl start {unidad}")
        detalle = (f"\n\nEstado\n------\n{_tapar(_estado(unidad))}"
                   f"\n\nÚltimas líneas del registro\n"
                   f"---------------------------\n{_tapar(_registro(unidad))}")

    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    mensaje["From"] = f"{a['nombre']} <{a['remitente']}>"
    mensaje["To"] = a["avisos"]
    mensaje.set_content(
        f"{encabezado}\n\nMáquina: {maquina}\nFecha: {cuando}{detalle}\n")
    return mensaje


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("unidad", nargs="?", default="",
                   help="nombre de la unidad que falló, p. ej. "
                        "totem-respaldo.service")
    p.add_argument("--probar", action="store_true",
                   help="manda un correo de prueba y sale")
    args = p.parse_args()

    a = _ajustes()
    faltan = [n for n in ("servidor", "puerto", "usuario", "password")
              if not a[n]]
    if faltan:
        print(f"El correo no está configurado: falta MAIL_"
              f"{faltan[0].upper()}. Revise el .env.", file=sys.stderr)
        return 1
    if not a["avisos"]:
        print("Falta CORREO_AVISOS en el .env: no se sabe a quién avisar.\n"
              "Agregue una línea como:\n"
              "    CORREO_AVISOS=usted@sucorreo.com", file=sys.stderr)
        return 1
    if not args.unidad and not args.probar:
        print("Diga qué unidad falló, o use --probar.", file=sys.stderr)
        return 2

    mensaje = armar(args.unidad or "(prueba)", prueba=args.probar)
    try:
        with smtplib.SMTP(a["servidor"], int(a["puerto"]),
                          timeout=TIEMPO_LIMITE) as smtp:
            if a["tls"]:
                smtp.starttls()
            if a["password"]:
                smtp.login(a["usuario"], a["password"])
            smtp.send_message(mensaje)
    except Exception as e:                       # noqa: BLE001
        # Que quede en el journal de ESTE servicio: si el aviso no sale,
        # alguien tiene que poder ver por qué.
        print(f"No se pudo enviar el aviso: {type(e).__name__}: {e}",
              file=sys.stderr)
        return 1

    print(f"Aviso enviado a {a['avisos']}: {mensaje['Subject']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
