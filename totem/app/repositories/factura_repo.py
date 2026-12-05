"""Repositorios de facturas, membresías y configuración.

Los métodos de escritura reciben el cursor desde el servicio, porque un
cobro completo (factura + detalle + membresías + abono) tiene que ocurrir
dentro de una sola transacción.
"""

from datetime import date
from decimal import Decimal

from app.db import obtener_cursor
from app.models.factura import Factura


class ConfiguracionRepositorio:

    def obtener(self, clave: str) -> str | None:
        with obtener_cursor() as cursor:
            cursor.execute(
                "SELECT valor FROM configuracion WHERE clave = %s", (clave,)
            )
            fila = cursor.fetchone()
        return fila["valor"] if fila else None

    def guardar(self, clave: str, valor: str) -> None:
        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO configuracion (clave, valor, fecha_actualizacion)
                VALUES (%s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (clave) DO UPDATE
                   SET valor = EXCLUDED.valor,
                       fecha_actualizacion = CURRENT_TIMESTAMP
                """,
                (clave, valor),
            )


class FacturaRepositorio:

    def siguiente_numero(self, cursor) -> str:
        """Toma el próximo número de la secuencia.

        Al venir de una secuencia, dos cobros simultáneos nunca reciben
        el mismo número.
        """
        cursor.execute(
            "SELECT 'F-' || lpad(nextval('seq_numero_factura')::text, 6, '0') AS numero"
        )
        return cursor.fetchone()["numero"]

    def siguiente_numero_historico(self, cursor) -> str:
        """Próximo número de la serie histórica, con prefijo H-.

        Serie aparte a propósito. La F- es la numeración real del
        gimnasio: si un registro histórico le consumiera un número,
        dejaría un hueco en una secuencia que se mira para cuadrar y
        nadie sabría por qué falta.
        """
        cursor.execute(
            "SELECT 'H-' || lpad(nextval('seq_numero_historico')::text, 6, '0')"
            " AS numero"
        )
        return cursor.fetchone()["numero"]

    def crear_historica(self, datos: dict, cursor) -> int:
        """Crea el respaldo de una vigencia cobrada fuera del sistema.

        El monto va en 0 y el real vive en nota_historica, que es
        texto. Así ninguna suma de dinero puede equivocarse: no hay
        nada que sumar. La base lo exige con chk_factura_historica_sin_monto,
        de modo que la regla no depende de que este método sea el único
        camino.
        """
        cursor.execute(
            """
            INSERT INTO facturas
                (numero_factura, id_cliente, id_empleado, metodo_pago,
                 descuento_porcentaje, iva_porcentaje, subtotal, iva, total,
                 estado, saldo_pendiente, es_carga_historica, nota_historica)
            VALUES (%(numero_factura)s, %(id_cliente)s, %(id_empleado)s,
                    'EFECTIVO', 0, 0, 0, 0, 0, 'EMITIDA', 0, TRUE,
                    %(nota_historica)s)
            RETURNING id_factura
            """,
            datos,
        )
        return cursor.fetchone()["id_factura"]

    def crear(self, datos: dict, cursor) -> int:
        cursor.execute(
            """
            INSERT INTO facturas
                (numero_factura, id_cliente, id_empleado, metodo_pago,
                 descuento_porcentaje, iva_porcentaje, subtotal, iva, total,
                 estado, saldo_pendiente)
            VALUES (%(numero_factura)s, %(id_cliente)s, %(id_empleado)s,
                    %(metodo_pago)s, %(descuento_porcentaje)s, %(iva_porcentaje)s,
                    %(subtotal)s, %(iva)s, %(total)s, %(estado)s, %(saldo_pendiente)s)
            RETURNING id_factura
            """,
            datos,
        )
        return cursor.fetchone()["id_factura"]

    def agregar_detalle(
        self,
        id_factura: int,
        id_producto: int | None,
        id_plan: int | None,
        cantidad: int,
        precio_unitario: Decimal,
        subtotal: Decimal,
        cursor,
    ) -> None:
        cursor.execute(
            """
            INSERT INTO detalle_factura
                (id_factura, id_producto, id_plan, cantidad, precio_unitario, subtotal)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (id_factura, id_producto, id_plan, cantidad, precio_unitario, subtotal),
        )

    def registrar_abono(
        self,
        id_factura: int,
        id_empleado: int,
        monto: Decimal,
        metodo_pago: str,
        cursor,
    ) -> int:
        cursor.execute(
            """
            INSERT INTO pagos_fiado (id_factura, id_empleado, monto, metodo_pago)
            VALUES (%s, %s, %s, %s) RETURNING id_pago
            """,
            (id_factura, id_empleado, monto, metodo_pago),
        )
        return cursor.fetchone()["id_pago"]

    def obtener(self, id_factura: int) -> Factura | None:
        with obtener_cursor() as cursor:
            cursor.execute(
                """
                SELECT f.*,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       c.cedula AS cliente_cedula,
                       c.correo AS cliente_correo,
                       e.nombre || ' ' || e.apellido AS empleado_nombre
                  FROM facturas f
                  JOIN clientes c ON c.id_cliente = f.id_cliente
                  JOIN empleados e ON e.id_empleado = f.id_empleado
                 WHERE f.id_factura = %s
                """,
                (id_factura,),
            )
            fila = cursor.fetchone()
            if fila is None:
                return None
            factura = Factura.desde_fila(fila)

            cursor.execute(
                """
                SELECT d.cantidad, d.precio_unitario, d.subtotal,
                       COALESCE(p.nombre, pm.nombre) AS nombre,
                       CASE WHEN d.id_plan IS NULL THEN 'producto' ELSE 'plan' END AS tipo
                  FROM detalle_factura d
                  LEFT JOIN productos p ON p.id_producto = d.id_producto
                  LEFT JOIN planes_membresia pm ON pm.id_plan = d.id_plan
                 WHERE d.id_factura = %s
                 ORDER BY d.id_detalle
                """,
                (id_factura,),
            )
            factura.detalle = cursor.fetchall()
        return factura


class MembresiaRepositorio:

    def fin_vigencia_actual(self, id_cliente: int, cursor) -> date | None:
        """Fecha en la que termina la membresía activa más larga.

        Se usa para que una renovación anticipada arranque donde termina
        la anterior, en vez de hacerle perder los días que le quedaban.
        """
        cursor.execute(
            """
            SELECT MAX(fecha_fin) AS fin
              FROM membresias
             WHERE id_cliente = %s
               AND estado = 'ACTIVA'
               AND fecha_fin >= CURRENT_DATE
            """,
            (id_cliente,),
        )
        fila = cursor.fetchone()
        return fila["fin"] if fila else None

    def listar(self, filtros: dict, limite: int = 200) -> list[dict]:
        """Membresías para la ventana de administración.

        Trae de qué respaldo salió cada una y si ese respaldo es una
        carga histórica, porque es lo primero que se pregunta al mirar
        una vigencia que no tiene venta detrás.
        """
        condiciones = ["TRUE"]
        parametros: list = []

        estado = (filtros.get("estado") or "vigentes").strip()
        if estado == "vigentes":
            condiciones.append(
                "m.estado = 'ACTIVA' AND m.fecha_fin >= CURRENT_DATE")
        elif estado == "vencidas":
            condiciones.append(
                "m.estado = 'ACTIVA' AND m.fecha_fin < CURRENT_DATE")
        elif estado == "historicas":
            condiciones.append("f.es_carga_historica")

        if filtros.get("q"):
            condiciones.append(
                "((c.nombre || ' ' || c.apellido) ILIKE %s OR c.cedula LIKE %s)")
            patron = f"%{filtros['q']}%"
            parametros += [patron, patron]

        with obtener_cursor() as cursor:
            cursor.execute(
                f"""
                SELECT m.id_membresia, m.id_cliente, m.fecha_inicio,
                       m.fecha_fin, m.dias_totales, m.dias_restantes,
                       m.estado,
                       (m.fecha_fin - CURRENT_DATE) AS dias,
                       c.nombre || ' ' || c.apellido AS cliente_nombre,
                       c.cedula,
                       p.nombre AS plan_nombre,
                       f.numero_factura, f.es_carga_historica,
                       f.nota_historica
                  FROM membresias m
                  JOIN clientes c ON c.id_cliente = m.id_cliente
                  JOIN planes_membresia p ON p.id_plan = m.id_plan
                  JOIN facturas f ON f.id_factura = m.id_factura
                 WHERE {' AND '.join(condiciones)}
                 ORDER BY m.fecha_fin DESC, c.apellido, c.nombre
                 LIMIT %s
                """,
                parametros + [limite],
            )
            return cursor.fetchall()

    def listar_por_cliente(self, id_cliente: int, cursor) -> list[dict]:
        """Las membresías del cliente, de la más nueva a la más vieja.

        Trae el nombre del plan y el número de factura para que la
        ficha pueda mostrar de qué venta salió cada vigencia: sin eso,
        corregir una fecha es corregir una fila sin saber cuál.
        """
        cursor.execute(
            """
            SELECT m.id_membresia, m.id_cliente, m.id_plan, m.id_factura,
                   m.fecha_inicio, m.fecha_fin, m.dias_totales,
                   m.dias_restantes, m.estado,
                   p.nombre AS plan_nombre,
                   f.numero_factura, f.fecha AS factura_fecha,
                   (m.estado = 'ACTIVA' AND m.fecha_fin >= CURRENT_DATE)
                       AS vigente
              FROM membresias m
              JOIN planes_membresia p ON p.id_plan = m.id_plan
              LEFT JOIN facturas f ON f.id_factura = m.id_factura
             WHERE m.id_cliente = %s
             ORDER BY m.fecha_inicio DESC, m.id_membresia DESC
            """,
            (id_cliente,),
        )
        return cursor.fetchall()

    def obtener(self, id_membresia: int, cursor) -> dict | None:
        cursor.execute(
            """
            SELECT m.*, p.nombre AS plan_nombre
              FROM membresias m
              JOIN planes_membresia p ON p.id_plan = m.id_plan
             WHERE m.id_membresia = %s
            """,
            (id_membresia,),
        )
        return cursor.fetchone()

    def mover_vigencia(self, id_membresia: int, inicio: date, fin: date,
                       cursor) -> None:
        """Deja la membresía empezando y terminando en otras fechas."""
        cursor.execute(
            """
            UPDATE membresias
               SET fecha_inicio = %s, fecha_fin = %s
             WHERE id_membresia = %s
            """,
            (inicio, fin, id_membresia),
        )

    def crear(self, datos: dict, cursor) -> int:
        cursor.execute(
            """
            INSERT INTO membresias
                (id_cliente, id_plan, id_factura, fecha_inicio, fecha_fin,
                 dias_totales, dias_restantes)
            VALUES (%(id_cliente)s, %(id_plan)s, %(id_factura)s,
                    %(fecha_inicio)s, %(fecha_fin)s,
                    %(dias_totales)s, %(dias_restantes)s)
            RETURNING id_membresia
            """,
            datos,
        )
        return cursor.fetchone()["id_membresia"]

    def enlazar_pareja(self, id_a: int, id_b: int, cursor) -> None:
        """Deja las dos membresías de una promo apuntándose entre sí."""
        cursor.execute(
            "UPDATE membresias SET id_membresia_pareja = %s WHERE id_membresia = %s",
            (id_b, id_a),
        )
        cursor.execute(
            "UPDATE membresias SET id_membresia_pareja = %s WHERE id_membresia = %s",
            (id_a, id_b),
        )

    def actualizar_cache_cliente(self, id_cliente: int, cursor) -> None:
        """Refresca clientes.vigente_hasta.

        La fuente de verdad es membresias; esta columna solo evita tener
        que cruzar tablas en consultas rápidas.
        """
        cursor.execute(
            """
            UPDATE clientes
               SET vigente_hasta = (
                     SELECT MAX(fecha_fin) FROM membresias
                      WHERE id_cliente = %s AND estado = 'ACTIVA'
                   )
             WHERE id_cliente = %s
            """,
            (id_cliente, id_cliente),
        )
