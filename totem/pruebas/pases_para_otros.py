"""Comprueba que un pase comprado para otra persona quede a su nombre.

Por que esta prueba existe
--------------------------
Quien paga tres pases para él y dos amigos no compra tres entradas
suyas: compra una para cada uno. Hasta ahora las tres quedaban a nombre
del que pagó, y el torniquete solo lo habría dejado pasar a él.

Tambien comprueba la vigencia, que es una decision del negocio: un pase
del dia vale el dia que se compro y nada mas. Antes el fin se ponia en
inicio + 1 y el acceso se decide con fecha_fin >= CURRENT_DATE, asi que
quien pagaba a las cinco de la tarde podia volver al otro dia a las
diez de la mañana sin pagar.

Uso:  python -m pruebas.pases_para_otros
"""
import json
import os
import sys
from datetime import date

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.services.cobro_service import CobroService  # noqa: E402
from app.services.validaciones import ErrorValidacion  # noqa: E402


def cobrar(servicio, id_cliente, id_plan, cantidad, acompaniantes):
    formulario = {
        "id_cliente": str(id_cliente),
        "forma_cobro": "contado",
        "metodo_pago": "EFECTIVO",
        "confirmar_dia": "si",
        "confirmar_pase": "si",
        "acompaniantes_json": json.dumps(acompaniantes),
    }
    items = [{"tipo": "plan", "id_item": id_plan, "cantidad": cantidad}]
    id_factura, _ = servicio.cobrar(formulario, items, id_empleado=1)
    return id_factura


BUZON = []


def _interceptar_correos():
    """Se queda con los mensajes en vez de mandarlos.

    Se reemplaza la entrega, no el envio: asi se ejerce todo el camino
    (armado del mensaje, una copia por persona, el hilo) y lo unico que
    no ocurre es hablar con el servidor de correo, que en una prueba no
    tiene por que estar levantado.
    """
    from app.services.correo_service import ServicioCorreo

    def guardar(self, mensaje):
        BUZON.append({
            "para": mensaje["To"],
            "asunto": mensaje["Subject"],
            "resumen": " ".join(
                mensaje.get_body(("plain",)).get_content().split())[:110],
        })

    ServicioCorreo._entregar = guardar
    # En desarrollo no hay servidor de correo configurado, y sin eso el
    # servicio se va sin mandar nada. Se le dice que si lo esta: lo que
    # se quiere probar es que el aviso se arme y salga uno por persona,
    # no la configuracion de la maquina.
    ServicioCorreo.configurado = classmethod(lambda cls: True)
    ServicioCorreo._ajustes = classmethod(lambda cls: {
        "servidor": "localhost", "puerto": 25, "usuario": "u",
        "password": "x", "tls": False,
        "remitente": "totem@ejemplo.com", "nombre": "Totem Climb Gym"})


def _revisar_correos(marca):
    """Espera a los hilos de envio y devuelve lo interceptado."""
    from app.services.correo_service import esperar_envios

    esperar_envios(10)
    return list(BUZON)


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor(commit=True) as cursor:
            cursor.execute("SELECT id_cliente FROM clientes "
                           " WHERE id_representante IS NULL AND NOT es_sistema "
                           " ORDER BY id_cliente LIMIT 1")
            id_cliente = cursor.fetchone()["id_cliente"]
            cursor.execute(
                # Se excluye la promo de pareja y se ordena: sin eso,
                # la prueba tomaba "un plan de un dia cualquiera" y el
                # motor podia devolver la promo del jueves, que exige
                # una segunda persona y habria hecho fallar la prueba
                # por una razon que no es la que se esta probando.
                "SELECT id_plan FROM planes_membresia "
                " WHERE unidad_duracion = 'DIA' AND duracion = 1 "
                "   AND activo AND NOT permite_pareja "
                " ORDER BY id_plan LIMIT 1")
            fila = cursor.fetchone()
            if fila is None:
                print("no hay plan de un dia activo; nada que probar")
                sys.exit(0)
            id_plan = fila["id_plan"]
            cursor.execute("UPDATE membresias SET estado = 'CANCELADA' "
                           " WHERE id_cliente = %s", (id_cliente,))

        _interceptar_correos()
        servicio = CobroService()
        # Una marca distinta por corrida: con una fija, las fichas
        # de una corrida anterior se cuentan como de esta.
        marca = "Prueba" + os.urandom(4).hex()
        # Con correo a proposito: sin el, el aviso no se manda y la
        # comprobacion de mas abajo pasaria sin haber ejercido nada.
        acompaniantes = [
            {"nombre": marca + "A", "apellido": "Acompaniante",
             "correo": f"{marca.lower()}a@ejemplo.com"},
            {"nombre": marca + "B", "apellido": "Acompaniante", "cedula": "",
             "correo": f"{marca.lower()}b@ejemplo.com"},
        ]

        id_factura = cobrar(servicio, id_cliente, id_plan, 3, acompaniantes)
        print(f"factura {id_factura}: 3 pases, 2 para otras personas")

        with obtener_cursor() as cursor:
            cursor.execute(
                """SELECT m.id_cliente, m.dias_totales, m.fecha_inicio,
                          m.fecha_fin,
                          c.nombre || ' ' || c.apellido AS quien
                     FROM membresias m
                     JOIN clientes c ON c.id_cliente = m.id_cliente
                    WHERE m.id_factura = %s
                 ORDER BY m.id_membresia""", (id_factura,))
            creadas = cursor.fetchall()

        for m in creadas:
            print(f"   {m['quien']}: {m['dias_totales']} entrada(s), "
                  f"{m['fecha_inicio']} al {m['fecha_fin']}")

        # 1. Tres personas, una vigencia cada una.
        if len(creadas) != 3:
            fallas.append(f"se crearon {len(creadas)} vigencias y deberian "
                          "ser 3, una por persona")
        if len({m["id_cliente"] for m in creadas}) != len(creadas):
            fallas.append("dos vigencias quedaron para el mismo cliente")
        for m in creadas:
            if m["dias_totales"] != 1:
                fallas.append(f"{m['quien']} quedo con {m['dias_totales']} "
                              "entradas y deberia tener 1")

        # 2. El pase del dia vale solo ese dia.
        for m in creadas:
            if m["fecha_fin"] != m["fecha_inicio"]:
                fallas.append(
                    f"el pase de {m['quien']} vale del {m['fecha_inicio']} al "
                    f"{m['fecha_fin']}: deberia valer un solo dia")

        # 3. Los acompañantes quedaron con ficha propia.
        with obtener_cursor() as cursor:
            cursor.execute("SELECT count(*) AS n FROM clientes "
                           " WHERE nombre LIKE %s", (marca + "%",))
            n = cursor.fetchone()["n"]
        if n != 2:
            fallas.append(f"se crearon {n} fichas de acompañante y deberian "
                          "ser 2")
        else:
            print("   los dos acompañantes quedaron con ficha propia")

        # 4. Mas personas que pases: se avisa.
        try:
            cobrar(servicio, id_cliente, id_plan, 2,
                   [{"nombre": "Uno"}, {"nombre": "Dos"}, {"nombre": "Tres"}])
            fallas.append("acepto 3 acompañantes para 2 pases")
        except ErrorValidacion as e:
            if "acompaniantes" in e.errores:
                print("   mas personas que pases: avisa")
            else:
                fallas.append(f"fallo por otra cosa: {list(e.errores)}")

        # 5. El comprador no puede ser su propio acompañante.
        try:
            cobrar(servicio, id_cliente, id_plan, 2,
                   [{"id_cliente": id_cliente}])
            fallas.append("dejo al comprador anotarse como acompañante")
        except ErrorValidacion as e:
            if "acompaniantes" in e.errores:
                print("   el comprador no puede anotarse a si mismo")
            else:
                fallas.append(f"fallo por otra cosa: {list(e.errores)}")

        # 6. Un plan SIN entradas comprado de a varios exige nombrar a
        #    todos: no hay donde guardar lo que nadie reclama.
        with obtener_cursor() as cursor:
            cursor.execute(
                "SELECT id_plan, nombre FROM planes_membresia "
                " WHERE dias_incluidos IS NULL AND activo "
                "   AND NOT permite_pareja LIMIT 1")
            mensual = cursor.fetchone()
        if mensual is not None:
            try:
                cobrar(servicio, id_cliente, mensual["id_plan"], 3, [])
                fallas.append(f"dejo vender 3 '{mensual['nombre']}' sin decir "
                              "para quien son los otros dos")
            except ErrorValidacion as e:
                if "acompaniantes" in e.errores:
                    print(f"   3 x '{mensual['nombre']}' sin nombrar: avisa")
                else:
                    fallas.append(f"fallo por otra cosa: {list(e.errores)}")

        # 7. La constancia sale a cada acompañante con correo, y en
        #    mensajes separados: nunca todos en "Para".
        enviados = _revisar_correos(marca)
        print(f"   correos de constancia: {len(enviados)}")
        if len(enviados) != 2:
            fallas.append(f"salieron {len(enviados)} constancias y deberian "
                          "ser 2, una por acompañante con correo")
        for m in enviados:
            if "," in m["para"]:
                fallas.append(f"un correo salio con varios destinatarios: "
                              f"{m['para']}")
            if "pase" not in m["asunto"].lower():
                fallas.append(f"asunto inesperado: {m['asunto']}")
        if enviados:
            print(f"      asunto: {enviados[0]['asunto']}")
            print(f"      cuerpo: {enviados[0]['resumen']}")

        # Se limpia lo que creo la prueba.
        with obtener_cursor(commit=True) as cursor:
            # Las vigencias primero, y por cliente además de por
            # factura: el acompañante puede tener otras de un intento
            # anterior, y la llave foránea no deja borrar su ficha.
            cursor.execute(
                """DELETE FROM membresias
                    WHERE id_factura = %s
                       OR id_cliente IN (SELECT id_cliente FROM clientes
                                          WHERE nombre LIKE %s)""",
                (id_factura, marca + "%"))
            cursor.execute("DELETE FROM detalle_factura WHERE id_factura = %s",
                           (id_factura,))
            cursor.execute("DELETE FROM facturas WHERE id_factura = %s",
                           (id_factura,))
            cursor.execute("DELETE FROM clientes WHERE nombre LIKE %s",
                           (marca + "%",))

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print("cada pase queda a nombre de quien lo va a usar, y vale un dia")


if __name__ == "__main__":
    main()
