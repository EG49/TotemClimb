"""Comprueba los avisos del panel: qué cuenta cada pestaña.

Por que esta prueba existe
--------------------------
La pestaña se llamaba "Membresías" y contaba las vencidas y por vencer.
El nombre decía una cosa y el número otra, y nadie lo nota hasta que
alguien toma una decision con ese numero.

Ahora cada pestaña se llama como lo que muestra, y esta prueba
comprueba que el nombre siga correspondiendo:

  Por vencer  solo mensualidades. Un pase del dia "por vencer" no es
              una noticia: vence mañana por definicion.
  Al dia      quien tiene vigencia hoy. No es un pendiente, es la
              consulta que antes no se podia hacer desde ninguna
              pantalla.
  Cumpleaños  solo con un paquete vigente de 5 entradas o mas. Es una
              decision del negocio, no una felicitacion a toda la base.

Uso:  python -m pruebas.avisos_panel
"""
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")

from app import crear_app  # noqa: E402
from app.db import obtener_cursor  # noqa: E402
from app.repositories.panel_repo import (  # noqa: E402
    DIAS_CUMPLEANIOS, ENTRADAS_PARA_CUMPLEANIOS, PanelRepositorio)


def _probar_quien_es_socio(repo):
    """Tres personas armadas a mano, tres respuestas distintas.

    El caso que importa es el tercero. "La membresia que mas lejos
    llega" se buscaba entre TODA vigencia activa, pases incluidos. A
    quien tiene la mensualidad y encima compra un pase, el pase le
    corre ese maximo un dia mas alla; la fila de la mensualidad deja
    de empatarlo y el socio desaparece de la lista por haber comprado
    de mas. Es el mismo defecto en "Por vencer", y ahi se lleva el
    aviso de renovacion con el.
    """
    fallas = []
    hoy = date.today()
    creados = {"clientes": [], "membresias": []}

    with obtener_cursor(commit=True) as cursor:
        cursor.execute(
            "SELECT id_plan FROM planes_membresia "
            " WHERE activo AND unidad_duracion = 'MES' ORDER BY id_plan LIMIT 1")
        mensual = cursor.fetchone()
        cursor.execute(
            "SELECT id_plan FROM planes_membresia "
            " WHERE activo AND unidad_duracion = 'DIA' AND duracion = 1 "
            " ORDER BY id_plan LIMIT 1")
        pase = cursor.fetchone()
        cursor.execute("SELECT id_factura FROM facturas ORDER BY id_factura "
                       " LIMIT 1")
        factura = cursor.fetchone()
        if not (mensual and pase and factura):
            print("   (faltan plan mensual, pase o factura; no se puede armar)")
            return fallas

        def cliente(nombre):
            cursor.execute(
                "INSERT INTO clientes (nombre, apellido) VALUES (%s, 'Prueba')"
                " RETURNING id_cliente", (nombre,))
            id_c = cursor.fetchone()["id_cliente"]
            creados["clientes"].append(id_c)
            return id_c

        def vigencia(id_cliente, plan, inicio, fin):
            cursor.execute(
                "INSERT INTO membresias (id_cliente, id_plan, id_factura,"
                " fecha_inicio, fecha_fin, estado) "
                "VALUES (%s, %s, %s, %s, %s, 'ACTIVA') RETURNING id_membresia",
                (id_cliente, plan["id_plan"], factura["id_factura"],
                 inicio, fin))
            creados["membresias"].append(cursor.fetchone()["id_membresia"])

        solo_pase = cliente("SoloPase")
        vigencia(solo_pase, pase, hoy, hoy)

        solo_mes = cliente("SoloMes")
        vigencia(solo_mes, mensual, hoy, hoy + timedelta(days=20))

        mes_y_pase = cliente("MesYPase")
        vigencia(mes_y_pase, mensual, hoy, hoy + timedelta(days=20))
        vigencia(mes_y_pase, pase, hoy + timedelta(days=21),
                 hoy + timedelta(days=21))

        por_vencer = cliente("PorVencerConPase")
        vigencia(por_vencer, mensual, hoy - timedelta(days=28),
                 hoy + timedelta(days=2))
        vigencia(por_vencer, pase, hoy + timedelta(days=5),
                 hoy + timedelta(days=5))

    try:
        activos = {v["id_cliente"]: v for v in repo.membresias_vigentes()}

        if solo_pase in activos:
            fallas.append("quien solo tiene un pase del dia aparece como "
                          "membresia activa")
        else:
            print("   solo un pase del dia: no cuenta como membresia")

        if solo_mes not in activos:
            fallas.append("quien tiene mensualidad no aparece como activa")
        else:
            print("   mensualidad: cuenta")

        if mes_y_pase not in activos:
            fallas.append("quien tiene mensualidad Y un pase desaparecio de "
                          "la lista: el pase le corrio el maximo")
        else:
            print(f"   mensualidad + pase: sigue contando, y por su "
                  f"{activos[mes_y_pase]['plan_nombre']}")

        # Limite alto a proposito: el de la pantalla es 20 y se llena
        # con membresias vencidas hace meses, asi que el caso armado
        # no entraria y la prueba pasaria sin haber comprobado nada.
        ids_por_vencer = {v["id_cliente"]
                          for v in repo.membresias_por_vencer(limite=5000)}
        if por_vencer not in ids_por_vencer:
            fallas.append("a quien tiene la mensualidad por vencer y encima "
                          "un pase no se le avisa de la renovacion")
        else:
            print("   mensualidad por vencer + pase: el aviso igual sale")
    finally:
        with obtener_cursor(commit=True) as cursor:
            if creados["membresias"]:
                cursor.execute("DELETE FROM membresias WHERE id_membresia = "
                               "ANY(%s)", (creados["membresias"],))
            if creados["clientes"]:
                cursor.execute("DELETE FROM clientes WHERE id_cliente = "
                               "ANY(%s)", (creados["clientes"],))
    return fallas


def main():
    app = crear_app()
    fallas = []
    with app.app_context():
        repo = PanelRepositorio()

        # --- Por vencer: ningun plan medido en dias ---
        por_vencer = repo.membresias_por_vencer()
        with obtener_cursor() as cursor:
            cursor.execute(
                """SELECT count(*) AS n
                     FROM membresias m
                     JOIN planes_membresia p ON p.id_plan = m.id_plan
                    WHERE m.estado = 'ACTIVA'
                      AND p.unidad_duracion = 'DIA'
                      AND m.fecha_fin <= CURRENT_DATE + 7""")
            pases_en_ventana = cursor.fetchone()["n"]
        nombres = {v["plan_nombre"] for v in por_vencer}
        print(f"por vencer: {len(por_vencer)} ({len(nombres)} planes distintos)")
        print(f"   pases que caerian en la ventana si no se filtraran: "
              f"{pases_en_ventana}")
        with obtener_cursor() as cursor:
            for v in por_vencer:
                cursor.execute(
                    "SELECT unidad_duracion FROM planes_membresia "
                    " WHERE nombre = %s", (v["plan_nombre"],))
                fila = cursor.fetchone()
                if fila and fila["unidad_duracion"] != "MES":
                    fallas.append(f"'{v['plan_nombre']}' se mide en dias y "
                                  "aparece en por vencer")
                    break
        if pases_en_ventana == 0:
            print("   (aviso: no hay pases en la ventana, el filtro no se "
                  "esta ejerciendo de verdad)")

        # --- Membresias activas: solo planes de 30 dias o mas ---
        #
        # Se arman tres casos a proposito en vez de contar lo que ya
        # hay. Contar la base con la misma condicion de la consulta
        # haria que la prueba repita la implementacion: pasaria aunque
        # las dos estuvieran mal de la misma manera.
        vigentes = repo.membresias_vigentes()
        if len({v["id_cliente"] for v in vigentes}) != len(vigentes):
            fallas.append("un cliente aparece dos veces en 'activas'")
        fallas.extend(_probar_quien_es_socio(repo))

        # --- Cumpleaños: solo con paquete grande, y que encuentre ---
        antes = repo.cumpleanios()
        print(f"cumpleaños: {len(antes)}")
        for c in antes:
            if c["dias_totales"] < ENTRADAS_PARA_CUMPLEANIOS:
                fallas.append(f"{c['cliente_nombre']} aparece con "
                              f"{c['dias_totales']} entradas")

        # Una consulta que devuelve cero no esta probada. Se le mueve el
        # cumpleaños a alguien que SI tiene paquete, y se comprueba que
        # aparezca; despues se deja como estaba.
        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                """SELECT c.id_cliente, c.fecha_nacimiento
                     FROM membresias m
                     JOIN clientes c ON c.id_cliente = m.id_cliente
                    WHERE m.estado = 'ACTIVA' AND m.fecha_fin >= CURRENT_DATE
                      AND m.dias_totales >= %s
                      AND c.fecha_nacimiento IS NOT NULL
                    LIMIT 1""", (ENTRADAS_PARA_CUMPLEANIOS,))
            candidato = cursor.fetchone()
        if candidato is None:
            print("   (no hay nadie con paquete grande; no se puede forzar)")
        else:
            original = candidato["fecha_nacimiento"]
            objetivo = date.today() + timedelta(days=2)
            movida = original.replace(month=objetivo.month, day=objetivo.day)
            try:
                with obtener_cursor(commit=True) as cursor:
                    cursor.execute("UPDATE clientes SET fecha_nacimiento = %s"
                                   " WHERE id_cliente = %s",
                                   (movida, candidato["id_cliente"]))
                forzado = repo.cumpleanios()
                if not any(c["id_cliente"] == candidato["id_cliente"]
                           for c in forzado):
                    fallas.append("con un cumpleaños dentro de la ventana, "
                                  "la consulta no lo encuentra")
                else:
                    print("   con un cumpleaños a 2 dias, lo encuentra")
            finally:
                with obtener_cursor(commit=True) as cursor:
                    cursor.execute("UPDATE clientes SET fecha_nacimiento = %s"
                                   " WHERE id_cliente = %s",
                                   (original, candidato["id_cliente"]))

        # Alguien sin paquete grande no debe colarse aunque cumpla hoy.
        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                """SELECT c.id_cliente, c.fecha_nacimiento
                     FROM clientes c
                    WHERE c.fecha_nacimiento IS NOT NULL
                      AND NOT EXISTS (
                            SELECT 1 FROM membresias m
                             WHERE m.id_cliente = c.id_cliente
                               AND m.estado = 'ACTIVA'
                               AND m.dias_totales >= %s)
                    LIMIT 1""", (ENTRADAS_PARA_CUMPLEANIOS,))
            sin_paquete = cursor.fetchone()
        if sin_paquete is not None:
            original = sin_paquete["fecha_nacimiento"]
            hoy = date.today()
            try:
                with obtener_cursor(commit=True) as cursor:
                    cursor.execute(
                        "UPDATE clientes SET fecha_nacimiento = %s "
                        " WHERE id_cliente = %s",
                        (original.replace(month=hoy.month, day=hoy.day),
                         sin_paquete["id_cliente"]))
                if any(c["id_cliente"] == sin_paquete["id_cliente"]
                       for c in repo.cumpleanios()):
                    fallas.append("alguien sin paquete grande aparece en "
                                  "cumpleaños")
                else:
                    print("   alguien sin paquete grande no aparece")
            finally:
                with obtener_cursor(commit=True) as cursor:
                    cursor.execute("UPDATE clientes SET fecha_nacimiento = %s"
                                   " WHERE id_cliente = %s",
                                   (original, sin_paquete["id_cliente"]))

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        sys.exit(1)
    print(f"cada pestaña cuenta lo que su nombre dice "
          f"(ventana de cumpleaños: {DIAS_CUMPLEANIOS} dias)")


if __name__ == "__main__":
    main()
