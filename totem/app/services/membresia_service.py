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
from app.repositories.factura_repo import MembresiaRepositorio
from app.db import obtener_cursor
from app.services.validaciones import ErrorValidacion

# Un margen para atrás generoso pero no infinito. Corregir una venta de
# hace meses es normal; fijar una vigencia en 2019 es un dedazo.
ANIOS_HACIA_ATRAS = 3
ANIOS_HACIA_ADELANTE = 2


class MembresiaService:

    def __init__(self):
        self.membresias = MembresiaRepositorio()
        self.bitacora = BitacoraRepositorio()

    def listar_de_cliente(self, id_cliente: int) -> list[dict]:
        with obtener_cursor() as cursor:
            return self.membresias.listar_por_cliente(id_cliente, cursor)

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
    def _leer_fecha(valor) -> date:
        if isinstance(valor, date):
            fecha = valor
        else:
            texto = (valor or "").strip()
            if not texto:
                raise ErrorValidacion(
                    {"fecha_inicio": "Escriba la fecha de inicio."})
            try:
                fecha = date.fromisoformat(texto)
            except ValueError:
                raise ErrorValidacion(
                    {"fecha_inicio": "La fecha no se entiende. Use el "
                                     "selector del calendario."})

        hoy = date.today()
        if fecha.year < hoy.year - ANIOS_HACIA_ATRAS:
            raise ErrorValidacion({
                "fecha_inicio": f"Esa fecha es de hace más de "
                                f"{ANIOS_HACIA_ATRAS} años. Si es correcta, "
                                "avise para revisarlo."})
        if fecha.year > hoy.year + ANIOS_HACIA_ADELANTE:
            raise ErrorValidacion({
                "fecha_inicio": "Esa fecha está demasiado adelante. Revise "
                                "el año."})
        return fecha
