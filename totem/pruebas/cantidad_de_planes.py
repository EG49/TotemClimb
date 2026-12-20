"""La cantidad de un plan son PERSONAS, nunca duración.

Por que esta prueba existe
--------------------------
Cinco pases son cinco personas entrando hoy, no una persona con cinco
dias seguidos. Dos paquetes de cinco son dos personas con cinco
entradas cada una, no una persona con diez entradas en sesenta dias.

Esto no es una convencion arbitraria: el catalogo ya tiene un producto
por cada duracion. "Senior 3 meses" cuesta $145 y la mensualidad $65,
asi que cobrar tres mensualidades como tres meses le cobraria $195 al
cliente por lo que el gimnasio vende a $145. La cantidad como duracion
compite con el propio catalogo y cobra de mas.

Lo que si crece con la cantidad son las entradas que nadie reclamo, que
se quedan con quien pago. En un plan sin entradas eso no se puede
hacer, y el cobro exige nombrar a todos antes; eso se comprueba en
pruebas/pases_para_otros.py.

Uso:  python -m pruebas.cantidad_de_planes
"""
import sys

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.repositories.catalogo_repo import PlanRepositorio  # noqa: E402
from app.services.cobro_service import CobroService  # noqa: E402


def una_venta(cursor, plan, id_cliente, id_factura, cantidad):
    cursor.execute("UPDATE membresias SET estado = 'CANCELADA' "
                   " WHERE id_cliente = %s", (id_cliente,))
    id_m = CobroService()._crear_membresia(plan, id_cliente, id_factura,
                                           cursor, cantidad)
    cursor.execute(
        """SELECT fecha_inicio, fecha_fin, dias_totales, dias_restantes
             FROM membresias WHERE id_membresia = %s""", (id_m,))
    fila = cursor.fetchone()
    cursor.execute("SELECT count(*) AS n FROM membresias "
                   " WHERE id_cliente = %s AND estado = 'ACTIVA'",
                   (id_cliente,))
    fila["filas"] = cursor.fetchone()["n"]
    fila["dias"] = (fila["fecha_fin"] - fila["fecha_inicio"]).days + 1
    return fila


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor(commit=True) as cursor:
            cursor.execute("SELECT id_cliente FROM clientes "
                           " WHERE NOT es_sistema"
                           " ORDER BY id_cliente LIMIT 1")
            id_cliente = cursor.fetchone()["id_cliente"]
            cursor.execute("SELECT id_factura FROM facturas LIMIT 1")
            id_factura = cursor.fetchone()["id_factura"]

            cursor.execute("SELECT id_plan, nombre, dias_incluidos "
                           "  FROM planes_membresia WHERE activo "
                           " ORDER BY nombre")
            planes = cursor.fetchall()
            if not planes:
                print("no hay planes activos; nada que probar")
                sys.exit(0)

            print("la duracion la decide el plan, no la cantidad:")
            for p in planes:
                plan = PlanRepositorio().obtener(p["id_plan"])
                uno = una_venta(cursor, plan, id_cliente, id_factura, 1)
                tres = una_venta(cursor, plan, id_cliente, id_factura, 3)

                print(f"   {p['nombre']:26} 1 unidad: {uno['dias']:3} d · "
                      f"3 unidades: {tres['dias']:3} d")

                if uno["dias"] != tres["dias"]:
                    fallas.append(
                        f"'{p['nombre']}': comprar 3 cambio la vigencia de "
                        f"{uno['dias']} a {tres['dias']} dias. La cantidad "
                        "son personas, no duracion")
                if uno["filas"] != 1 or tres["filas"] != 1:
                    fallas.append(f"'{p['nombre']}': se creo mas de una "
                                  "vigencia para la misma persona")

                # Las entradas que nadie reclamo se quedan con quien
                # pago, asi que esas si crecen con la cantidad.
                if p["dias_incluidos"]:
                    esperadas = p["dias_incluidos"] * 3
                    if tres["dias_totales"] != esperadas:
                        fallas.append(
                            f"'{p['nombre']}': 3 unidades dejaron "
                            f"{tres['dias_totales']} entradas y deberian "
                            f"dejar {esperadas}")
                    if tres["dias_restantes"] != tres["dias_totales"]:
                        fallas.append(f"'{p['nombre']}': las entradas "
                                      "restantes no arrancan completas")

            cursor.execute("UPDATE membresias SET estado = 'CANCELADA' "
                           " WHERE id_cliente = %s", (id_cliente,))

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print("la cantidad son personas: la duracion la decide el plan")


if __name__ == "__main__":
    main()
