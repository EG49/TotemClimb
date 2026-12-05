"""Registrar una vigencia pasada no mueve ni un centavo.

Por que esta prueba existe
--------------------------
membresias.id_factura es NOT NULL, asi que una vigencia cargada a mano
necesita un respaldo en facturas. Ese respaldo es lo peligroso: una
fila en la tabla del dinero que no es dinero. Si alguna consulta la
suma o la cuenta, el gimnasio decide con un ingreso que no existe, y
un total mal sumado no se nota hasta que alguien decide algo con el.

La defensa es que el respaldo va en 0 y el monto real vive en una nota
de texto. Pero "va en 0" es una afirmacion, y una afirmacion que nadie
comprueba es una suposicion. Esta prueba compara TODO lo que reporta
plata antes y despues de crear una vigencia historica, y exige que no
haya cambiado nada.

Tambien comprueba lo que el 0 no puede defender solo: los conteos y
los listados. Un respaldo con total 0 no mueve una suma, pero si
aparece en el listado de facturas, en la cola del SRI o en el contador
de facturas del empleado.

Uso:  python -m pruebas.vigencia_historica
"""
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.repositories.consulta_factura_repo import (  # noqa: E402
    ConsultaFacturaRepositorio)
from app.repositories.contabilidad_repo import (  # noqa: E402
    ContabilidadRepositorio)
from app.repositories.empleado_repo import EmpleadoRepositorio  # noqa: E402
from app.repositories.panel_repo import PanelRepositorio  # noqa: E402
from app.services.membresia_service import MembresiaService  # noqa: E402
from app.services.validaciones import ErrorValidacion  # noqa: E402


def retrato(id_empleado):
    """Todo lo que reporta plata o cuenta facturas, en un diccionario."""
    hoy = date.today()
    desde, hasta = hoy - timedelta(days=365), hoy + timedelta(days=1)
    conta = ContabilidadRepositorio()
    consulta = ConsultaFacturaRepositorio()
    filtros = {"estado": "todas", "tipo": "todos"}

    # Las cifras de membresias quedan fuera a proposito: registrar una
    # vigencia SI tiene que moverlas, es lo que viene a hacer. Lo que
    # no puede moverse es la plata y el conteo de facturas, y eso es lo
    # que este retrato vigila.
    DE_MEMBRESIAS = {"membresias_activas", "vencen_pronto", "total_clientes"}

    foto = {}
    foto.update({f"panel_{k}": v
                 for k, v in PanelRepositorio().estadisticas().items()
                 if k not in DE_MEMBRESIAS})
    foto.update({f"conta_{k}": v
                 for k, v in conta.resumen(desde, hasta).items()})
    foto["facturas_listadas"] = consulta.contar(filtros)
    foto.update({f"resumen_{k}": v
                 for k, v in consulta.resumen(filtros).items()})
    foto["por_dia"] = sum(f["n_facturas"] for f in conta.por_dia(desde, hasta))
    foto["por_vendedor"] = sum(f["n_facturas"]
                               for f in conta.por_vendedor(desde, hasta))
    foto["facturas_del_empleado"] = (
        EmpleadoRepositorio().actividad(id_empleado)["facturas"])
    return foto


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        with obtener_cursor() as cursor:
            cursor.execute("SELECT id_empleado FROM empleados "
                           " ORDER BY id_empleado LIMIT 1")
            id_empleado = cursor.fetchone()["id_empleado"]
            cursor.execute("SELECT id_cliente, nombre || ' ' || apellido AS q"
                           "  FROM clientes WHERE id_representante IS NULL"
                           " ORDER BY id_cliente LIMIT 1")
            cliente = cursor.fetchone()
            cursor.execute("SELECT id_plan, nombre FROM planes_membresia "
                           " WHERE activo AND unidad_duracion = 'MES' "
                           " ORDER BY id_plan LIMIT 1")
            plan = cursor.fetchone()

        antes = retrato(id_empleado)

        servicio = MembresiaService()
        inicio = date.today() - timedelta(days=7)
        creada = servicio.crear_historica(
            {
                "id_cliente": str(cliente["id_cliente"]),
                "id_plan": str(plan["id_plan"]),
                "fecha_inicio": inicio.isoformat(),
                "fecha_fin": (inicio + timedelta(days=29)).isoformat(),
                "nota_historica": "$65, efectivo, cobrado en el mostrador "
                                  "antes de que existiera el sistema.",
            },
            id_empleado,
        )
        print(f"vigencia creada para {cliente['q']}: {plan['nombre']}, "
              f"{creada['fecha_inicio']} al {creada['fecha_fin']}")

        id_membresia = creada["id_membresia"]
        with obtener_cursor() as cursor:
            cursor.execute(
                """SELECT f.id_factura, f.numero_factura, f.total,
                          f.es_carga_historica, f.sri_estado
                     FROM facturas f
                     JOIN membresias m ON m.id_factura = f.id_factura
                    WHERE m.id_membresia = %s""", (id_membresia,))
            respaldo = cursor.fetchone()
        print(f"   respaldo {respaldo['numero_factura']}: "
              f"total {respaldo['total']}, historica "
              f"{respaldo['es_carga_historica']}, sri {respaldo['sri_estado']}")

        try:
            # 1. Ni un centavo, ni una factura de mas, en ningun lado.
            despues = retrato(id_empleado)
            for clave, valor in antes.items():
                if despues[clave] != valor:
                    fallas.append(f"{clave} paso de {valor} a {despues[clave]} "
                                  "al registrar una vigencia historica")
            if not fallas:
                print(f"   {len(antes)} cifras de plata comparadas, "
                      "ninguna se movio")

            # 1b. Y el acceso SI se movio: para eso se registra.
            #     Una prueba que solo comprueba que nada paso, pasaria
            #     igual si la funcion no hiciera nada.
            vigentes = {v["id_cliente"]
                        for v in PanelRepositorio().membresias_vigentes()}
            if cliente["id_cliente"] not in vigentes:
                fallas.append("la persona no quedo como membresia activa")
            else:
                print("   y la persona si quedo como membresia activa")

            # 2. El respaldo existe y esta marcado.
            if not respaldo["es_carga_historica"]:
                fallas.append("el respaldo no quedo marcado como historico")
            if respaldo["total"] != 0:
                fallas.append(f"el respaldo quedo con total "
                              f"{respaldo['total']} y deberia ser 0")
            if not respaldo["numero_factura"].startswith("H-"):
                fallas.append(f"el respaldo tomo el numero "
                              f"{respaldo['numero_factura']}: deberia ir en "
                              "la serie H-, no consumir la F-")
            else:
                print(f"   numero propio, sin tocar la serie real")

            # 3. Nunca al SRI. No es una opcion del codigo: la base lo
            #    rechaza, asi que tampoco pasa desde una consola.
            if respaldo["sri_estado"] is not None:
                fallas.append("el respaldo quedo en la cola del SRI")
            with obtener_cursor(commit=True) as cursor:
                try:
                    cursor.execute(
                        "UPDATE facturas SET sri_estado = 'PENDIENTE' "
                        " WHERE id_factura = %s", (respaldo["id_factura"],))
                    fallas.append("la base dejo mandar al SRI un respaldo "
                                  "historico")
                except Exception:
                    print("   la base rechaza mandarlo al SRI")

            # 4. La persona quedo vigente de verdad.
            with obtener_cursor() as cursor:
                cursor.execute("SELECT vigente_hasta FROM clientes "
                               " WHERE id_cliente = %s",
                               (cliente["id_cliente"],))
                cache = cursor.fetchone()["vigente_hasta"]
            if cache is None or cache < creada["fecha_fin"]:
                fallas.append(f"la ficha quedo en {cache} y la vigencia "
                              f"llega al {creada['fecha_fin']}")
            else:
                print("   la ficha del cliente quedo al dia")

            # 5. Sin nota no se registra: es el unico lugar donde esta
            #    el monto, asi que sin ella el registro no sirve.
            try:
                servicio.crear_historica(
                    {"id_cliente": str(cliente["id_cliente"]),
                     "id_plan": str(plan["id_plan"]),
                     "fecha_inicio": inicio.isoformat(),
                     "fecha_fin": inicio.isoformat(),
                     "nota_historica": "   "}, id_empleado)
                fallas.append("registro una vigencia historica sin nota")
            except ErrorValidacion as e:
                if "nota_historica" in e.errores:
                    print("   sin nota: avisa")
                else:
                    fallas.append(f"fallo por otra cosa: {list(e.errores)}")

            # 6. El fin antes del inicio no se acepta.
            try:
                servicio.crear_historica(
                    {"id_cliente": str(cliente["id_cliente"]),
                     "id_plan": str(plan["id_plan"]),
                     "fecha_inicio": date.today().isoformat(),
                     "fecha_fin": (date.today()
                                   - timedelta(days=3)).isoformat(),
                     "nota_historica": "x"}, id_empleado)
                fallas.append("acepto una vigencia que termina antes de "
                              "empezar")
            except ErrorValidacion as e:
                if "fecha_fin" in e.errores:
                    print("   fin antes del inicio: avisa")
                else:
                    fallas.append(f"fallo por otra cosa: {list(e.errores)}")
        finally:
            with obtener_cursor(commit=True) as cursor:
                cursor.execute("DELETE FROM bitacora WHERE entidad = "
                               "'MEMBRESIA' AND id_entidad = %s",
                               (id_membresia,))
                cursor.execute("DELETE FROM membresias WHERE id_membresia = %s",
                               (id_membresia,))
                cursor.execute("DELETE FROM facturas WHERE id_factura = %s",
                               (respaldo["id_factura"],))
                cursor.execute(
                    """UPDATE clientes c SET vigente_hasta = (
                         SELECT MAX(fecha_fin) FROM membresias
                          WHERE id_cliente = c.id_cliente
                            AND estado = 'ACTIVA')
                        WHERE c.id_cliente = %s""", (cliente["id_cliente"],))

    print()
    if fallas:
        for f in fallas:
            print("FALLA:", f)
        sys.exit(1)
    print("una vigencia historica da acceso y no mueve plata")


if __name__ == "__main__":
    main()
