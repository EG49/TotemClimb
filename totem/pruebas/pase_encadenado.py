"""Avisar cuando un pase del día se encadena sobre otro.

Por que esta prueba existe
--------------------------
Los planes se encadenan a proposito: quien renueva el mes antes de que
se le acabe no pierde los dias que ya pago. El codigo lo hace asi:

    inicio = fin_actual if (fin_actual and fin_actual >= hoy) else hoy

Aplicado al pase del dia eso da un resultado que nadie pidio. Tres
pases comprados el mismo dia no quedan como tres entradas sueltas para
usar cuando se quiera, sino como tres dias corridos:

    compra 1: del 02/12 al 03/12
    compra 2: del 03/12 al 04/12
    compra 3: del 04/12 al 05/12

Quien compra tres pases casi siempre quiere venir tres dias distintos.
Nada en la pantalla decia lo contrario, y el cobro salia sin una sola
queja: el socio se iba creyendo que tenia tres entradas guardadas.

No se bloquea, se avisa y se deja cobrar, igual que con la promo atada
a un dia. El gimnasio puede tener una razon; lo que no puede es que
pase por descuido.

Uso:  python -m pruebas.pase_encadenado
"""
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.services.cobro_service import CobroService  # noqa: E402
from app.services.validaciones import ErrorValidacion  # noqa: E402

CLAVE = "pase_encadenado"


def preparar(cursor):
    """Un cliente con vigencia corriendo y el plan del pase del dia."""
    cursor.execute("SELECT id_cliente FROM clientes"
                   " WHERE NOT es_sistema ORDER BY id_cliente LIMIT 1")
    id_cliente = cursor.fetchone()["id_cliente"]
    cursor.execute("SELECT id_factura FROM facturas ORDER BY id_factura LIMIT 1")
    id_factura = cursor.fetchone()["id_factura"]
    cursor.execute(
        # Sin el filtro de pareja y sin orden, esto tomaba "un plan de
        # un dia cualquiera" y a veces caia en la promo del jueves, que
        # exige una segunda persona: la prueba fallaba por el pedido de
        # la pareja y no por lo que venia a comprobar. La promo tiene
        # su propia prueba en pruebas/promo_jueves.py.
        "SELECT id_plan FROM planes_membresia "
        " WHERE unidad_duracion = 'DIA' AND duracion = 1 AND activo "
        "   AND NOT permite_pareja ORDER BY id_plan LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:
        print("no hay ningun plan de un solo dia activo; nada que probar")
        sys.exit(0)
    id_plan = fila["id_plan"]

    cursor.execute("UPDATE membresias SET estado = 'CANCELADA' "
                   " WHERE id_cliente = %s", (id_cliente,))
    hoy = date.today()
    cursor.execute(
        """INSERT INTO membresias (id_cliente, id_plan, id_factura,
                                   fecha_inicio, fecha_fin, dias_totales,
                                   dias_restantes, estado)
           VALUES (%s, %s, %s, %s, %s, 1, 1, 'ACTIVA')""",
        (id_cliente, id_plan, id_factura, hoy, hoy + timedelta(days=1)))
    return id_cliente, id_plan


def cobrar(servicio, id_cliente, id_plan, confirmando):
    formulario = {
        "id_cliente": str(id_cliente),
        "forma_cobro": "contado",
        "metodo_pago": "EFECTIVO",
        "confirmar_dia": "si",          # el aviso del dia se estudia aparte
    }
    if confirmando:
        formulario["confirmar_pase"] = "si"
    items = [{"tipo": "plan", "id_item": id_plan, "cantidad": 1}]
    return servicio.cobrar(formulario, items, id_empleado=1)


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor(commit=True) as cursor:
            id_cliente, id_plan = preparar(cursor)
        servicio = CobroService()

        # 1. Sin confirmar: tiene que avisar.
        try:
            cobrar(servicio, id_cliente, id_plan, confirmando=False)
            fallas.append("cobro un segundo pase del dia sin avisar nada")
        except ErrorValidacion as e:
            if CLAVE in e.errores:
                print(f"avisa: {e.errores[CLAVE]}")
            else:
                fallas.append(
                    f"fallo por otra cosa y no por el pase encadenado: "
                    f"{list(e.errores)}")

        # 2. El aviso tiene que poder confirmarse, o seria un bloqueo.
        #    Un aviso del que no se puede salir no es un aviso.
        try:
            cobrar(servicio, id_cliente, id_plan, confirmando=True)
            print("confirmando, deja cobrar")
        except ErrorValidacion as e:
            if CLAVE in e.errores:
                fallas.append("confirmando el aviso, igual no deja cobrar")
            else:
                fallas.append(f"confirmando, fallo por: {list(e.errores)}")

        # 3. Sin vigencia corriendo no debe molestar a nadie.
        with obtener_cursor(commit=True) as cursor:
            cursor.execute("UPDATE membresias SET estado = 'CANCELADA'"
                           " WHERE id_cliente = %s", (id_cliente,))
        try:
            cobrar(servicio, id_cliente, id_plan, confirmando=False)
            print("sin vigencia previa, cobra sin avisar")
        except ErrorValidacion as e:
            if CLAVE in e.errores:
                fallas.append("avisa aunque el cliente no tenga vigencia")
            else:
                fallas.append(f"fallo por: {list(e.errores)}")

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print("el pase encadenado avisa, se puede confirmar, y no molesta de mas")


if __name__ == "__main__":
    main()
