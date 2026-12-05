"""Correcciones a mano sobre la vigencia de una membresía.

Para qué existe
---------------
La venta se registra cuando se cobra, pero la vigencia no siempre
empieza ese día. Alguien llega con un plan de tres meses que compró
hace dos, o se le vende un mes por adelantado para que arranque el
primero. El sistema no tiene forma de saberlo: lo sabe la persona del
mostrador.

Esto le deja al administrador fijar la fecha de inicio a mano.

Qué hace al mover la fecha
--------------------------
Se mueve el bloque entero, conservando lo que duraba. Un plan de tres
meses sigue durando tres meses; lo que cambia es dónde empieza.

Eso es mejor que recalcular el fin desde el plan, porque la duración
guardada puede no ser la del plan: comprar siete pases del día hace
una sola membresía con una ventana de siete días. Recalcular desde el
plan la dejaría en uno y le borraría seis días pagados.
"""
from datetime import date

from app.repositories.bitacora_repo import BitacoraRepositorio
from app.repositories.factura_repo import (FacturaRepositorio,
                                           MembresiaRepositorio)
from app.db import obtener_cursor
from app.services.validaciones import ErrorValidacion

# Un margen para atrás generoso pero no infinito. Corregir una venta de
# hace meses es normal; fijar una vigencia en 2019 es un dedazo.
ANIOS_HACIA_ATRAS = 3
ANIOS_HACIA_ADELANTE = 2


class MembresiaService:

    def __init__(self):
        self.membresias = MembresiaRepositorio()
        self.facturas = FacturaRepositorio()
        self.bitacora = BitacoraRepositorio()

    def listar_de_cliente(self, id_cliente: int) -> list[dict]:
        with obtener_cursor() as cursor:
            return self.membresias.listar_por_cliente(id_cliente, cursor)

    def crear_historica(self, formulario: dict, id_empleado: int) -> dict:
        """Registra una vigencia cobrada antes de que existiera el sistema.

        Por qué no se cobra y ya
        ------------------------
        Esa plata ya se facturó en el otro lado. Cobrarla acá la
        contaría dos veces, y el gimnasio decidiría con un ingreso que
        no existe.

        Por qué igual se crea un respaldo
        ---------------------------------
        membresias.id_factura es NOT NULL y eso no se toca: es lo que
        garantiza que toda vigencia se pueda rastrear. El respaldo
        existe para sostener la membresía, va en 0 y queda marcado.

        El monto real va en la nota, que es texto. Es la diferencia
        entre que una suma no deba incluirlo y que no pueda.
        """
        errores: dict[str, str] = {}

        id_cliente = _entero(formulario.get("id_cliente"))
        if not id_cliente:
            errores["id_cliente"] = "Elija a la persona."
        id_plan = _entero(formulario.get("id_plan"))
        if not id_plan:
            errores["id_plan"] = "Elija el plan."

        nota = (formulario.get("nota_historica") or "").strip()
        if not nota:
            errores["nota_historica"] = (
                "Escriba dónde quedó el cobro: monto, forma de pago y "
                "fecha. Es el único lugar donde va a estar.")

        inicio = fin = None
        try:
            inicio = self._leer_fecha(formulario.get("fecha_inicio"))
        except ErrorValidacion as e:
            errores.update(e.errores)
        try:
            fin = self._leer_fecha(formulario.get("fecha_fin"),
                                   campo="fecha_fin")
        except ErrorValidacion as e:
            errores.update(e.errores)
        if inicio and fin and fin < inicio:
            errores["fecha_fin"] = "El fin no puede ser antes del inicio."

        if errores:
            raise ErrorValidacion(errores)

        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                "SELECT nombre || ' ' || apellido AS quien FROM clientes "
                " WHERE id_cliente = %s", (id_cliente,))
            fila = cursor.fetchone()
            if fila is None:
                raise ErrorValidacion({"id_cliente": "Esa persona ya no existe."})
            quien = fila["quien"]

            cursor.execute(
                "SELECT nombre, dias_incluidos FROM planes_membresia "
                " WHERE id_plan = %s", (id_plan,))
            plan = cursor.fetchone()
            if plan is None:
                raise ErrorValidacion({"id_plan": "Ese plan ya no existe."})

            id_factura = self.facturas.crear_historica(
                {
                    "numero_factura":
                        self.facturas.siguiente_numero_historico(cursor),
                    "id_cliente": id_cliente,
                    "id_empleado": id_empleado,
                    "nota_historica": nota,
                },
                cursor,
            )

            entradas = plan["dias_incluidos"]
            id_membresia = self.membresias.crear(
                {
                    "id_cliente": id_cliente,
                    "id_plan": id_plan,
                    "id_factura": id_factura,
                    "fecha_inicio": inicio,
                    "fecha_fin": fin,
                    "dias_totales": entradas,
                    "dias_restantes": entradas,
                },
                cursor,
            )
            self.membresias.actualizar_cache_cliente(id_cliente, cursor)
            creada = self.membresias.obtener(id_membresia, cursor)

        # Después de la transacción: la bitácora abre la suya, y anotar
        # antes dejaría constancia de algo que todavía podía fallar.
        self.bitacora.registrar(
            id_empleado=id_empleado,
            accion="MEMBRESIA_HISTORICA_CREADA",
            entidad="MEMBRESIA",
            id_entidad=id_membresia,
            detalle={
                "cliente": quien,
                "id_cliente": id_cliente,
                "plan": plan["nombre"],
                "inicio": inicio.isoformat(),
                "fin": fin.isoformat(),
                "nota": nota,
            },
        )
        return creada

    def cambiar_inicio(self, id_membresia: int, nuevo_inicio,
                       id_empleado: int) -> dict:
        """Mueve la vigencia para que empiece en otra fecha.

        Devuelve la membresía ya movida. Lanza ErrorValidacion con un
        mensaje para la pantalla si la fecha no sirve.
        """
        inicio = self._leer_fecha(nuevo_inicio)

        with obtener_cursor(commit=True) as cursor:
            membresia = self.membresias.obtener(id_membresia, cursor)
            if membresia is None:
                raise ErrorValidacion(
                    {"fecha_inicio": "Esa membresía ya no existe."})

            anterior_inicio = membresia["fecha_inicio"]
            anterior_fin = membresia["fecha_fin"]
            if inicio == anterior_inicio:
                return membresia

            # Se conserva lo que duraba, no se recalcula desde el plan.
            duracion = anterior_fin - anterior_inicio
            fin = inicio + duracion

            self.membresias.mover_vigencia(id_membresia, inicio, fin, cursor)
            # La vigencia del cliente es un caché de esta tabla: si no
            # se refresca, la ficha sigue mostrando la fecha vieja.
            self.membresias.actualizar_cache_cliente(
                membresia["id_cliente"], cursor)
            movida = self.membresias.obtener(id_membresia, cursor)

        # Fuera de la transacción y después de ella: la bitácora abre la
        # suya propia, así que anotarlo antes dejaría constancia de un
        # cambio que todavía podía fallar.
        self.bitacora.registrar(
            id_empleado=id_empleado,
            accion="MEMBRESIA_FECHA_CAMBIADA",
            entidad="MEMBRESIA",
            id_entidad=id_membresia,
            detalle={
                "plan": membresia["plan_nombre"],
                "id_cliente": membresia["id_cliente"],
                "antes": {"inicio": anterior_inicio.isoformat(),
                          "fin": anterior_fin.isoformat()},
                "ahora": {"inicio": inicio.isoformat(),
                          "fin": fin.isoformat()},
            },
        )
        return movida

    @staticmethod
    def _leer_fecha(valor, campo: str = "fecha_inicio") -> date:
        """El campo viaja como argumento para que el error caiga donde
        está el problema. Antes decía siempre 'fecha_inicio' y en el
        formulario de carga histórica eso pintaba el error en el campo
        equivocado: el empleado corregía el que estaba bien."""
        if isinstance(valor, date):
            fecha = valor
        else:
            texto = (valor or "").strip()
            if not texto:
                raise ErrorValidacion({campo: "Escriba la fecha."})
            try:
                fecha = date.fromisoformat(texto)
            except ValueError:
                raise ErrorValidacion(
                    {campo: "La fecha no se entiende. Use el "
                            "selector del calendario."})

        hoy = date.today()
        if fecha.year < hoy.year - ANIOS_HACIA_ATRAS:
            raise ErrorValidacion({
                campo: f"Esa fecha es de hace más de "
                       f"{ANIOS_HACIA_ATRAS} años. Si es correcta, "
                       "avise para revisarlo."})
        if fecha.year > hoy.year + ANIOS_HACIA_ADELANTE:
            raise ErrorValidacion({
                campo: "Esa fecha está demasiado adelante. Revise el año."})
        return fecha


def _entero(valor) -> int:
    try:
        return int(valor or 0)
    except (TypeError, ValueError):
        return 0
