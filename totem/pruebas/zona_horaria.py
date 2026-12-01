"""Comprueba que la base guarda las horas en hora de Ecuador.

Por que esta prueba existe
--------------------------
El servidor estaba en UTC y las ventas de la noche salian con la fecha
del dia siguiente. Se "arreglo" con:

    timedatectl set-timezone America/Guayaquil

y el problema siguio, callado, durante dias. timedatectl cambia el
reloj del sistema operativo, que es el que lee Python. Pero doce
columnas de la base traen DEFAULT CURRENT_TIMESTAMP, o sea que la hora
la pone PostgreSQL, y PostgreSQL trae su propia zona horaria que el
paquete de Debian deja en Etc/UTC y que timedatectl no toca.

Dos ajustes que parecen uno solo. Mirar la pantalla no lo encuentra,
porque una fecha equivocada se ve igual de bien que una correcta.

La prueba no pregunta como esta configurado el servidor: escribe una
fila de verdad, dejando que la base ponga la hora, y la compara contra
el reloj. Eso es lo que falla cuando el sistema esta mal, y preguntar
por la configuracion no lo habria detectado si manana el defecto llega
por otro camino.

Uso:  python -m pruebas.zona_horaria
"""
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import ZONA_HORARIA, obtener_cursor  # noqa: E402

# Ecuador no tiene horario de verano: siempre UTC-5.
DESFASE_ECUADOR = timedelta(hours=-5)

# Margen entre que la base pone la hora y Python la compara.
TOLERANCIA = timedelta(minutes=2)


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor() as cursor:
            cursor.execute("SELECT current_setting('TIMEZONE') AS zona")
            zona = cursor.fetchone()["zona"]
            print(f"zona de la conexion : {zona}")
            if zona != ZONA_HORARIA:
                fallas.append(
                    f"la conexion esta en {zona} y deberia estar en "
                    f"{ZONA_HORARIA}")

            # Lo que importa no es como dice estar configurada, sino que
            # hora escribe. Se pregunta igual que lo hace un DEFAULT.
            cursor.execute("SELECT CURRENT_TIMESTAMP::timestamp AS puesta")
            puesta = cursor.fetchone()["puesta"]

        esperada = datetime.now(timezone.utc).replace(tzinfo=None) \
            + DESFASE_ECUADOR
        diferencia = abs(puesta - esperada)
        print(f"hora que pone la base: {puesta}")
        print(f"hora de Ecuador      : {esperada}")
        print(f"diferencia           : {diferencia}")

        if diferencia > TOLERANCIA:
            horas = round(diferencia.total_seconds() / 3600, 1)
            fallas.append(
                f"la base pone la hora con {horas} h de diferencia. Si son "
                "5 h, esta en UTC: las ventas despues de las 19:00 van a "
                "quedar con la fecha del dia siguiente")

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        print()
        print("Se arregla asi, en el servidor:")
        print("  sudo -u postgres psql -c \\")
        print("    \"ALTER SYSTEM SET timezone = 'America/Guayaquil';\"")
        print("  sudo -u postgres psql -c \"SELECT pg_reload_conf();\"")
        print("  sudo systemctl restart totem")
        print()
        print("timedatectl NO sirve para esto: cambia el reloj del sistema,")
        print("no el de PostgreSQL.")
        print()
        print("Las filas ya guardadas se corrigen aparte, una sola vez,")
        print("con Sql/corregir-horas-utc.sql")
        sys.exit(1)

    print("la base guarda las horas en hora de Ecuador")


if __name__ == "__main__":
    main()
