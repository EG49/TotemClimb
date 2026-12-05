"""Comprueba que comprar varios planes de una vez sume entradas.

Siete pases del dia son siete PERSONAS entrando hoy, no una persona
con siete dias seguidos. Los paquetes y las mensualidades si multiplican
la vigencia: dos paquetes de treinta dias son sesenta.

Por que esta prueba existe
--------------------------
Siete pases del dia tienen que quedar como UNA membresia con siete
entradas, no como siete membresias encadenadas una detras de otra.

La diferencia no se ve en la factura, que cobra 70 dolares en los dos
casos. Se ve meses despues, cuando el torniquete empiece a descontar:
con siete entradas el socio elige cuando usarlas, y con siete dias
corridos ya se le vencieron.

La ventana de vigencia tambien se multiplica. Mientras el torniquete
no descuente nada, esa ventana es lo unico que controla el acceso, asi
que estirarla mas que lo comprado seria regalar dias. Cuando el
torniquete este conectado habra que revisar esto a proposito.

Uso:  python -m pruebas.cantidad_de_planes
"""
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.models.catalogo import MES  # noqa: E402
from app.repositories.catalogo_repo import PlanRepositorio  # noqa: E402
from app.services.cobro_service import CobroService  # noqa: E402


def una_venta(cursor, plan, id_cliente, id_factura, cantidad):
    """Deja al cliente sin vigencia y vende `cantidad` del plan."""
    cursor.execute("UPDATE membresias SET estado = 'CANCELADA' "
                   " WHERE id_cliente = %s", (id_cliente,))
    id_m = CobroService()._crear_membresia(plan, id_cliente, id_factura,
                                           cursor, cantidad)
    cursor.execute(
        """SELECT fecha_inicio, fecha_fin, dias_totales, dias_restantes
             FROM membresias WHERE id_membresia = %s""", (id_m,))
    fila = cursor.fetchone()
    cursor.execute("SELECT count(*) AS n FROM membresias "
                   " WHERE id_cliente = %s AND estado = 'ACTIVA'", (id_cliente,))
    fila["filas"] = cursor.fetchone()["n"]
    return fila


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor(commit=True) as cursor:
            cursor.execute("SELECT id_cliente FROM clientes "
                           " ORDER BY id_cliente LIMIT 1")
            id_cliente = cursor.fetchone()["id_cliente"]
            cursor.execute("SELECT id_factura FROM facturas LIMIT 1")
            id_factura = cursor.fetchone()["id_factura"]

            cursor.execute("SELECT id_plan FROM planes_membresia "
                           " WHERE unidad_duracion = 'DIA' AND duracion = 1 "
                           "   AND activo LIMIT 1")
            fila = cursor.fetchone()
            if fila is None:
                print("no hay plan de un dia activo; nada que probar")
                sys.exit(0)
            pase = PlanRepositorio().obtener(fila["id_plan"])

            m = una_venta(cursor, pase, id_cliente, id_factura, 7)
            print(f"7 x '{pase.nombre}': {m['filas']} membresia(s), "
                  f"{m['dias_totales']} entradas, vigente del "
                  f"{m['fecha_inicio']} al {m['fecha_fin']}")

            if m["filas"] != 1:
                fallas.append(f"creo {m['filas']} membresias en vez de una "
                              "sola con todas las entradas")
            esperadas = (pase.dias_incluidos or 0) * 7
            if m["dias_totales"] != esperadas:
                fallas.append(f"anoto {m['dias_totales']} entradas y "
                              f"deberian ser {esperadas}")
            if m["dias_restantes"] != m["dias_totales"]:
                fallas.append("las entradas restantes no arrancan completas")
            # En un pase del dia la cantidad son PERSONAS, no dias:
            # siete pases son siete personas entrando hoy, no una
            # persona con siete dias seguidos. La vigencia no se
            # estira; lo que crece son las entradas.
            dias = (m["fecha_fin"] - m["fecha_inicio"]).days + 1
            if dias != 1:
                fallas.append(f"siete pases dieron {dias} dias de vigencia: "
                              "la cantidad no debe estirar el pase del dia")

            # Comprar uno solo no debe cambiar de comportamiento.
            uno = una_venta(cursor, pase, id_cliente, id_factura, 1)
            if uno["dias_totales"] != (pase.dias_incluidos or 0):
                fallas.append("comprar uno solo dejo de funcionar como antes")
            else:
                print(f"1 x '{pase.nombre}': {uno['dias_totales']} entrada, "
                      f"hasta el {uno['fecha_fin']}")

            # Un plan por meses multiplica meses, no dias.
            cursor.execute("SELECT id_plan, nombre FROM planes_membresia "
                           " WHERE unidad_duracion = 'MES' AND activo LIMIT 1")
            fila = cursor.fetchone()
            if fila is not None:
                mensual = PlanRepositorio().obtener(fila["id_plan"])
                tres = una_venta(cursor, mensual, id_cliente, id_factura, 3)
                largo = (tres["fecha_fin"] - tres["fecha_inicio"]).days
                print(f"3 x '{mensual.nombre}': del {tres['fecha_inicio']} "
                      f"al {tres['fecha_fin']} ({largo} dias)")
                if largo < 85 or largo > 95:
                    fallas.append(f"tres meses duraron {largo} dias")

            # No se deja basura en la base de desarrollo.
            cursor.execute("UPDATE membresias SET estado = 'CANCELADA' "
                           " WHERE id_cliente = %s", (id_cliente,))

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print("comprar varios suma entradas en una sola membresia")


if __name__ == "__main__":
    main()
