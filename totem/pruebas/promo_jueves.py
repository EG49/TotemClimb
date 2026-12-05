"""La promo del jueves caduca el mismo dia, para las dos personas.

Por que esta prueba existe
--------------------------
La promo del jueves es un pase de un dia que cubre a dos personas. Esas
dos condiciones se decidieron por separado y nadie habia comprobado que
se sostengan juntas.

La vigencia de un dia ya estaba probada para el pase del dia, pero por
un camino distinto: ahi las personas de mas entran como acompañantes y
el fin se calcula una vez. En la promo la segunda persona entra por
permite_pareja, que es otro trecho de codigo y hasta hoy no tenia
ninguna prueba. Si la segunda membresia se armara con otra regla, el
acompañante entraria gratis al dia siguiente y nadie se enteraria: el
ingreso se decide con fecha_fin >= CURRENT_DATE.

Tambien comprueba los dos avisos que el plan debe disparar, porque un
aviso que no salta no es un aviso:
  * el plan es de un dia -> encadenarlo sobre una vigencia que sigue
    corriendo avisa;
  * el plan es de jueves -> venderlo otro dia avisa.

Uso:  python -m pruebas.promo_jueves
"""
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.services.cobro_service import CobroService  # noqa: E402
from app.services.validaciones import ErrorValidacion  # noqa: E402

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado",
        "domingo"]


def formulario(id_cliente, id_pareja, **extra):
    base = {
        "id_cliente": str(id_cliente),
        "id_cliente_pareja": str(id_pareja) if id_pareja else "",
        "forma_cobro": "contado",
        "metodo_pago": "EFECTIVO",
        "confirmar_dia": "si",
        "confirmar_pase": "si",
    }
    base.update(extra)
    return base


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                "SELECT id_plan, nombre, dia_semana FROM planes_membresia "
                " WHERE activo AND permite_pareja "
                "   AND unidad_duracion = 'DIA' AND duracion = 1 "
                " ORDER BY id_plan LIMIT 1")
            plan = cursor.fetchone()
            if plan is None:
                print("no hay promo de un dia para dos personas; "
                      "nada que probar")
                sys.exit(0)

            cursor.execute(
                "SELECT id_cliente, nombre || ' ' || apellido AS quien "
                "  FROM clientes WHERE id_representante IS NULL "
                " ORDER BY id_cliente LIMIT 2")
            gente = cursor.fetchall()
            if len(gente) < 2:
                print("hacen falta dos clientes; nada que probar")
                sys.exit(0)
            uno, dos = gente
            # Se parte de cero: una vigencia corriendo encadenaria el
            # pase y el fin dejaria de ser hoy por una razon legitima,
            # con lo que la prueba pasaria sin comprobar nada.
            cursor.execute(
                "UPDATE membresias SET estado = 'CANCELADA' "
                " WHERE id_cliente IN (%s, %s)",
                (uno["id_cliente"], dos["id_cliente"]))

        print(f"plan: {plan['nombre']} "
              f"(solo {DIAS[plan['dia_semana']]})"
              if plan["dia_semana"] is not None else f"plan: {plan['nombre']}")

        servicio = CobroService()
        items = [{"tipo": "plan", "id_item": plan["id_plan"], "cantidad": 1}]
        hoy = date.today()

        # 1. Las dos vigencias empiezan y terminan hoy.
        id_factura, _ = servicio.cobrar(
            formulario(uno["id_cliente"], dos["id_cliente"]),
            items, id_empleado=1)
        with obtener_cursor() as cursor:
            cursor.execute(
                """SELECT m.fecha_inicio, m.fecha_fin, m.id_membresia_pareja AS id_pareja,
                          c.nombre || ' ' || c.apellido AS quien
                     FROM membresias m
                     JOIN clientes c ON c.id_cliente = m.id_cliente
                    WHERE m.id_factura = %s
                 ORDER BY m.id_membresia""", (id_factura,))
            creadas = cursor.fetchall()

        print(f"factura {id_factura}:")
        for m in creadas:
            print(f"   {m['quien']}: {m['fecha_inicio']} al {m['fecha_fin']}")

        if len(creadas) != 2:
            fallas.append(f"se crearon {len(creadas)} vigencias y deberian "
                          "ser 2, una por persona")
        for m in creadas:
            if m["fecha_inicio"] != hoy or m["fecha_fin"] != hoy:
                fallas.append(
                    f"la promo de {m['quien']} vale del {m['fecha_inicio']} "
                    f"al {m['fecha_fin']}: deberia valer solo hoy ({hoy})")
        if creadas and not all(m["id_pareja"] for m in creadas):
            fallas.append("las dos vigencias no quedaron enlazadas entre si")

        # 2. Sin la segunda persona no se cobra.
        try:
            servicio.cobrar(formulario(uno["id_cliente"], None),
                            items, id_empleado=1)
            fallas.append("cobro la promo de dos personas con una sola")
        except ErrorValidacion as e:
            if "id_cliente_pareja" in e.errores:
                print("   sin la segunda persona: avisa")
            else:
                fallas.append(f"fallo por otra cosa: {list(e.errores)}")

        # 3. Encadenada sobre una vigencia que corre: avisa.
        #    El aviso depende de es_pase_de_un_dia, que sale de la
        #    duracion del plan y no de su nombre. Si alguien lo atara
        #    al nombre, la promo se escaparia por acá.
        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                "UPDATE clientes SET vigente_hasta = %s WHERE id_cliente = %s",
                (hoy + timedelta(days=5), uno["id_cliente"]))
        try:
            servicio.cobrar(
                formulario(uno["id_cliente"], dos["id_cliente"],
                           confirmar_pase="no"),
                items, id_empleado=1)
            fallas.append("no aviso al encadenar la promo sobre una "
                          "vigencia que sigue corriendo")
        except ErrorValidacion as e:
            if "pase_encadenado" in e.errores:
                print("   encadenada sobre una vigencia vigente: avisa")
            else:
                fallas.append(f"fallo por otra cosa: {list(e.errores)}")

        # 4. Vendida fuera de su dia: avisa.
        if plan["dia_semana"] is not None:
            if hoy.weekday() == plan["dia_semana"]:
                print(f"   hoy es {DIAS[hoy.weekday()]}: el aviso de dia "
                      "no corresponde probarlo")
            else:
                try:
                    servicio.cobrar(
                        formulario(dos["id_cliente"], uno["id_cliente"],
                                   confirmar_dia="no"),
                        items, id_empleado=1)
                    fallas.append(
                        f"vendio la promo de {DIAS[plan['dia_semana']]} "
                        f"un {DIAS[hoy.weekday()]} sin avisar")
                except ErrorValidacion as e:
                    if "dia_semana" in e.errores:
                        print(f"   vendida un {DIAS[hoy.weekday()]}: avisa")
                    else:
                        fallas.append(
                            f"fallo por otra cosa: {list(e.errores)}")

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("la promo del jueves caduca el mismo dia, para las dos personas")


if __name__ == "__main__":
    main()
