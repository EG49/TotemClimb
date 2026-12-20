"""Consultas del Panel general: estadísticas y avisos.

Los avisos son lo que el personal necesita ver al abrir el sistema:
membresías por vencer, menores que cumplieron 18 y siguen con
representante, facturas fiadas sin saldar, quién está al día, y los
cumpleaños de los socios que compran paquetes.
"""

from datetime import date

from app.db import obtener_cursor
from app.repositories.contabilidad_repo import MOVIMIENTOS

DIAS_AVISO = 7

# Cuántos días antes se avisa de un cumpleaños. Avisar solo el mismo
# día no sirve de nada: no da tiempo a preparar nada.
DIAS_CUMPLEANIOS = 7

# Desde cuántas entradas un paquete cuenta como "cliente de paquete".
# Es una decisión del negocio, no técnica: se guarda acá para que se
# cambie en un lugar y no buscándola dentro de una consulta.
ENTRADAS_PARA_CUMPLEANIOS = 5

# Desde cuántos días un plan cuenta como membresía y no como pase.
#
# "Membresías activas" contaba toda vigencia viva, y un pase del día
# es una fila en membresias igual que una mensualidad: una promo de
# jueves aparecía bajo un rótulo que dice membresías. Peor, la misma
# promo quedaba fuera de "Por vencer", que sí filtraba. La misma cosa
# estaba adentro de una tarjeta y afuera de la otra.
DIAS_PARA_SER_MEMBRESIA = 30


def _dura_lo_de_una_membresia(alias: str) -> str:
    """Condición SQL: ese plan dura 30 días o más.

    Sale de la duración del plan, no de su nombre ni de una lista
    escrita a mano. Un plan nuevo —una promo de martes, un pase de
    fin de semana— queda del lado correcto sin que nadie se acuerde
    de venir a agregarlo acá. Las listas a mano se quedan atrás; ya
    nos pasó con los campos del formulario y con las acciones de la
    bitácora.
    """
    return (f"(CASE WHEN {alias}.unidad_duracion = 'MES' "
            f"THEN {alias}.duracion * 30 ELSE {alias}.duracion END) "
            f">= {DIAS_PARA_SER_MEMBRESIA}")


class PanelRepositorio:

    def estadisticas(self) -> dict:
        with obtener_cursor() as cursor:
            cursor.execute(
                f"""
                SELECT
                  -- El recuadro grande y la pestaña de avisos se
                  -- llaman igual: "Membresías activas". Tienen que
                  -- contar igual. El recuadro contaba toda vigencia
                  -- viva, pases incluidos, así que el mismo nombre
                  -- mostraba dos números distintos en la misma
                  -- pantalla. Dos números con un nombre no se
                  -- descubren: se decide con el que se miró primero.
                  (SELECT count(DISTINCT m.id_cliente) FROM membresias m
                     JOIN planes_membresia p ON p.id_plan = m.id_plan
                    WHERE m.estado = 'ACTIVA' AND m.fecha_fin >= CURRENT_DATE
                      AND {_dura_lo_de_una_membresia("p")})
                    AS membresias_activas,
                  -- Igual acá con "Vencen esta semana" y la pestaña
                  -- "Por vencer", que se queda en MES: un pase del día
                  -- vence dentro de la semana por definición, así que
                  -- sin filtrar este número subía con cada pase
                  -- vendido y parecía una ola de bajas.
                  (SELECT count(DISTINCT m.id_cliente) FROM membresias m
                     JOIN planes_membresia p ON p.id_plan = m.id_plan
                    WHERE m.estado = 'ACTIVA'
                      AND p.unidad_duracion = 'MES'
                      AND m.fecha_fin BETWEEN CURRENT_DATE
                                          AND CURRENT_DATE + %s)
                    AS vencen_pronto,
                  -- Lo que entró HOY a la caja, con el mismo criterio
                  -- que Contabilidad: las ventas cobradas en el
                  -- momento, más los abonos de fiadas recibidos hoy
                  -- aunque la factura sea de otro día. Si el panel y
                  -- el reporte contaran distinto, quien cuadra la caja
                  -- no sabría a cuál creerle.
                  (SELECT COALESCE(SUM(m.monto), 0)
                     FROM ({MOVIMIENTOS}) m
                    WHERE m.fecha = CURRENT_DATE)
                    AS ingreso_hoy,
                  (SELECT count(*)
                     FROM ({MOVIMIENTOS}) m
                    WHERE m.fecha = CURRENT_DATE)
                    AS facturas_hoy,
                  (SELECT COALESCE(SUM(saldo_pendiente), 0) FROM facturas
                    WHERE estado = 'PENDIENTE') AS por_cobrar,
                  -- Sin las fichas de sistema: el consumidor final no
                  -- es un socio y no debe sumar en el conteo.
                  (SELECT count(*) FROM clientes WHERE NOT es_sistema)
                    AS total_clientes
                """,
                (DIAS_AVISO,),
            )
            return cursor.fetchone()

    def membresias_por_vencer(self, limite: int = 20) -> list[dict]:
        """Vencidas y por vencer, las más urgentes primero."""
        with obtener_cursor() as cursor:
            cursor.execute(
                """
                SELECT c.id_cliente,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       c.cedula, c.telefono,
                       m.fecha_fin,
                       (m.fecha_fin - CURRENT_DATE) AS dias,
                       p.nombre AS plan_nombre
                  FROM membresias m
                  JOIN clientes c ON c.id_cliente = m.id_cliente
                  JOIN planes_membresia p ON p.id_plan = m.id_plan
                 WHERE m.estado = 'ACTIVA'
                   -- Solo lo que se mide en meses. Un pase del día
                   -- "por vencer" no es una noticia: vence el mismo
                   -- día por definición, y nadie lo renueva por aviso.
                   --
                   -- Ojo: esta pestaña se queda en MES y "Membresías
                   -- activas" usa 30 días o más, así que un paquete de
                   -- pases cuenta allá y no acá. Es a propósito y es
                   -- discutible; está anotado para que se decida, no
                   -- para que se descubra.
                   AND p.unidad_duracion = 'MES'
                   AND m.fecha_fin <= CURRENT_DATE + %s
                   -- Solo la membresía más larga de cada cliente: si ya
                   -- renovó, no debe aparecer como por vencer.
                   --
                   -- El máximo se toma entre membresías, no entre todo.
                   -- Antes miraba toda vigencia activa: a quien tenía
                   -- la mensualidad por vencer y encima un pase del
                   -- día, el pase le corría el máximo un día más allá,
                   -- la fila de la mensualidad dejaba de ser el máximo
                   -- y el aviso de renovación desaparecía. Se le perdía
                   -- el aviso justo a quien más compra.
                   AND m.fecha_fin = (
                         SELECT MAX(m2.fecha_fin) FROM membresias m2
                           JOIN planes_membresia p2 ON p2.id_plan = m2.id_plan
                          WHERE m2.id_cliente = m.id_cliente
                            AND m2.estado = 'ACTIVA'
                            AND p2.unidad_duracion = 'MES'
                       )
                 ORDER BY m.fecha_fin
                 LIMIT %s
                """,
                (DIAS_AVISO, limite),
            )
            return cursor.fetchall()

    def membresias_vigentes(self, limite: int = 200) -> list[dict]:
        """Quién está al día hoy y hasta cuándo.

        No es un pendiente, es una consulta: hasta ahora no había
        ninguna pantalla donde ver quiénes son los socios activos.

        Se toma la membresía que más lejos llega de cada cliente, para
        que alguien con un mes y un paquete de pases aparezca una sola
        vez y con la fecha que de verdad le vale.

        Solo planes de 30 días o más. Un pase del día no es una
        membresía y no tiene por qué contarse como tal: quien compró
        la promo del jueves no es socio, es alguien que entró un día.
        El paquete de 5 pases sí entra, porque dura 30 días.
        """
        with obtener_cursor() as cursor:
            cursor.execute(
                """
                SELECT c.id_cliente,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       c.telefono,
                       m.fecha_fin,
                       (m.fecha_fin - CURRENT_DATE) AS dias,
                       m.dias_restantes,
                       p.nombre AS plan_nombre
                  FROM membresias m
                  JOIN clientes c ON c.id_cliente = m.id_cliente
                  JOIN planes_membresia p ON p.id_plan = m.id_plan
                 WHERE m.estado = 'ACTIVA'
                   AND m.fecha_fin >= CURRENT_DATE
                   AND """ + _dura_lo_de_una_membresia("p") + """
                   -- El máximo, entre membresías. Si mirara toda
                   -- vigencia activa, a quien tiene la mensualidad y
                   -- encima un pase el pase le correría el máximo y la
                   -- fila de la mensualidad dejaría de empatarlo: el
                   -- socio desaparecería de esta lista por haber
                   -- comprado de más.
                   AND m.fecha_fin = (
                         SELECT MAX(m2.fecha_fin) FROM membresias m2
                           JOIN planes_membresia p2 ON p2.id_plan = m2.id_plan
                          WHERE m2.id_cliente = m.id_cliente
                            AND m2.estado = 'ACTIVA'
                            AND """ + _dura_lo_de_una_membresia("p2") + """
                       )
                 ORDER BY m.fecha_fin, c.apellido, c.nombre
                 LIMIT %s
                """,
                (limite,),
            )
            return cursor.fetchall()

    def cumpleanios(self, limite: int = 20) -> list[dict]:
        """Cumpleaños de quienes tienen un paquete vigente grande.

        Decisión del negocio: solo los socios que hoy tienen un paquete
        activo de ENTRADAS_PARA_CUMPLEANIOS entradas o más. No es una
        felicitación automática a toda la base, es un aviso para los
        clientes que sostienen el gimnasio.

        La comparación va sobre día y mes, no sobre la fecha completa,
        porque el año de nacimiento nunca coincide. Y se arma con un
        rango de días para que funcione cuando la ventana cruza de
        diciembre a enero, que es el caso que rompe las comparaciones
        ingenuas de mes y día.
        """
        with obtener_cursor() as cursor:
            cursor.execute(
                """
                WITH proximos AS (
                    SELECT generate_series(0, %s) AS dia
                )
                SELECT DISTINCT ON (c.id_cliente)
                       c.id_cliente,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       c.telefono, c.fecha_nacimiento,
                       pr.dia AS faltan,
                       (CURRENT_DATE + pr.dia) AS fecha_cumple,
                       EXTRACT(YEAR FROM age(CURRENT_DATE + pr.dia,
                                             c.fecha_nacimiento))::int AS cumple,
                       m.dias_restantes, m.dias_totales,
                       p.nombre AS plan_nombre
                  FROM clientes c
                  JOIN proximos pr
                    ON to_char(c.fecha_nacimiento, 'MM-DD')
                     = to_char(CURRENT_DATE + pr.dia, 'MM-DD')
                  JOIN membresias m ON m.id_cliente = c.id_cliente
                   AND m.estado = 'ACTIVA'
                   AND m.fecha_fin >= CURRENT_DATE
                   AND m.dias_totales >= %s
                  JOIN planes_membresia p ON p.id_plan = m.id_plan
                 WHERE c.fecha_nacimiento IS NOT NULL

                 ORDER BY c.id_cliente, pr.dia, m.dias_totales DESC
                """,
                (DIAS_CUMPLEANIOS, ENTRADAS_PARA_CUMPLEANIOS),
            )
            filas = cursor.fetchall()
        # El DISTINCT ON exige ordenar por id_cliente, así que el orden
        # que importa se aplica acá: primero los que cumplen antes.
        filas.sort(key=lambda f: f["faltan"])
        return filas[:limite]

    def mayoria_de_edad(self, limite: int = 20) -> list[dict]:
        """Menores que ya cumplieron 18 y siguen con representante."""
        with obtener_cursor() as cursor:
            cursor.execute(
                """
                SELECT c.id_cliente,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       c.fecha_nacimiento,
                       EXTRACT(YEAR FROM age(c.fecha_nacimiento))::int AS edad,
                       r.nombre || ' ' || r.apellido AS representante_nombre
                  FROM clientes c
                  JOIN clientes r ON r.id_cliente = c.id_representante
                 WHERE c.id_representante IS NOT NULL
                   AND c.fecha_nacimiento IS NOT NULL
                   AND age(c.fecha_nacimiento) >= INTERVAL '18 years'
                 ORDER BY c.fecha_nacimiento
                 LIMIT %s
                """,
                (limite,),
            )
            return cursor.fetchall()

    def fiadas_pendientes(self, limite: int = 20) -> list[dict]:
        with obtener_cursor() as cursor:
            cursor.execute(
                """
                SELECT f.id_factura, f.numero_factura, f.fecha, f.total,
                       f.saldo_pendiente,
                       c.id_cliente,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       (CURRENT_DATE - f.fecha::date) AS dias_desde
                  FROM facturas f
                  JOIN clientes c ON c.id_cliente = f.id_cliente
                 WHERE f.estado = 'PENDIENTE'
                 ORDER BY f.fecha
                 LIMIT %s
                """,
                (limite,),
            )
            return cursor.fetchall()
