"""Servicio de cobro: el corazón del sistema.

Reglas que viven aquí:

  * Los totales SIEMPRE se recalculan en el servidor a partir de los
    precios de la base. Lo que manda el navegador solo dice qué ítems y
    en qué cantidad, nunca cuánto cuestan.
  * Los precios del catálogo INCLUYEN IVA. El IVA se extrae del total,
    no se suma encima: el cliente paga el precio de la lista.
  * Si cualquier ítem de la factura tiene permite_descuento = false, el
    descuento queda bloqueado para la factura completa.
  * Un plan con permite_pareja genera dos membresías enlazadas entre sí,
    desde la misma factura.
  * Una renovación anticipada arranca donde termina la vigencia actual,
    para que el cliente no pierda los días que le quedaban.
  * Una venta fiada queda PENDIENTE con su saldo; el monto recibido al
    momento se guarda como el primer abono.
  * Todo el cobro ocurre en una sola transacción.
"""

import json
import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from flask import current_app

from app.db import obtener_cursor
from app.models.catalogo import DIA, DIAS_SEMANA, MES
from app.models.factura import (
    CENTAVO,
    EMITIDA,
    METODOS_PAGO,
    PENDIENTE,
    PLAN,
    PRODUCTO,
    LineaCobro,
    Totales,
)
from app.repositories.catalogo_repo import PlanRepositorio, ProductoRepositorio
from app.repositories.cliente_repo import ClienteRepositorio
from app.repositories.factura_repo import (
    ConfiguracionRepositorio,
    FacturaRepositorio,
    MembresiaRepositorio,
)
from app.repositories.posible_cliente_repo import PosibleClienteRepositorio
from app.services.bloque_service import TOPE_CONSUMIDOR_FINAL
from app.services.sri_service import ServicioSri
from app.services import bitacora_service as bit
from app.services.bitacora_service import BitacoraService
from app.services.configuracion_service import CLAVE_IVA, interpretar_iva
from app.services.validaciones import ErrorValidacion

# El IVA se lee desde configuracion_service, que es el dueño de esa
# clave. Acá no se vuelve a definir ni a interpretar: tener dos
# copias de esa lógica fue la causa de que un IVA en 0 se ignorara.
CANTIDAD_MAXIMA = 99


def sumar_meses(fecha: date, meses: int) -> date:
    """Suma meses respetando el fin de mes.

    El 31 de enero más un mes da 28 o 29 de febrero, no un error.
    """
    indice = fecha.month - 1 + meses
    anio = fecha.year + indice // 12
    mes = indice % 12 + 1
    dia = min(fecha.day, calendar.monthrange(anio, mes)[1])
    return date(anio, mes, dia)


def _a_decimal(valor, por_defecto=None) -> Decimal | None:
    if valor is None or str(valor).strip() == "":
        return por_defecto
    try:
        return Decimal(str(valor).strip().replace(",", "."))
    except InvalidOperation:
        return None


class CobroService:

    def __init__(self):
        self.clientes = ClienteRepositorio()
        self.productos = ProductoRepositorio()
        self.planes = PlanRepositorio()
        self.facturas = FacturaRepositorio()
        self.membresias = MembresiaRepositorio()
        self.configuracion = ConfiguracionRepositorio()
        self.bitacora = BitacoraService()
        self.posibles = PosibleClienteRepositorio()
        self.sri = ServicioSri()

    # --- Lectura ------------------------------------------------------

    def iva_vigente(self) -> Decimal:
        # Se delega en configuracion_service para que el cobro y la
        # pantalla de configuración nunca puedan discrepar.
        return interpretar_iva(self.configuracion.obtener(CLAVE_IVA))

    def catalogo_para_cobrar(self) -> dict:
        """Productos y planes activos, para la lista única de la pantalla."""
        return {
            "productos": self.productos.listar(),
            "planes": self.planes.listar(),
        }

    # --- Armado de líneas ---------------------------------------------

    def _construir_lineas(self, items: list[dict]) -> tuple[list[LineaCobro], dict]:
        """Convierte lo que llegó del formulario en líneas con precio real.

        El precio NUNCA viene del navegador: se lee de la base.
        """
        lineas, errores = [], {}

        for indice, item in enumerate(items):
            tipo = item.get("tipo")
            id_item = item.get("id_item")
            cantidad = item.get("cantidad", 1)

            try:
                id_item = int(id_item)
                cantidad = int(cantidad)
            except (TypeError, ValueError):
                errores[f"item_{indice}"] = "Ítem inválido."
                continue

            if cantidad < 1 or cantidad > CANTIDAD_MAXIMA:
                errores[f"item_{indice}"] = (
                    f"La cantidad debe estar entre 1 y {CANTIDAD_MAXIMA}."
                )
                continue

            if tipo == PRODUCTO:
                producto = self.productos.obtener(id_item)
                if producto is None or not producto.activo:
                    errores[f"item_{indice}"] = "Ese producto ya no está disponible."
                    continue
                lineas.append(
                    LineaCobro(
                        tipo=PRODUCTO,
                        id_item=producto.id_producto,
                        nombre=producto.nombre,
                        precio_unitario=producto.precio,
                        cantidad=cantidad,
                    )
                )

            elif tipo == PLAN:
                plan = self.planes.obtener(id_item)
                if plan is None or not plan.activo:
                    errores[f"item_{indice}"] = "Ese plan ya no está disponible."
                    continue
                # La cantidad vale también para los planes. Siete pases
                # son siete entradas, y tres pases pueden ser para tres
                # personas distintas.
                #
                # Antes esto estaba fijo en 1, y la pantalla sí dejaba
                # elegir la cantidad: el total de la lista decía $70 y
                # la factura cobraba $10. No se notó porque la prueba
                # llamaba a la creación de la membresía directamente,
                # sin pasar por acá. Probar la función en vez del camino
                # deja fuera justo el trecho donde estaba el defecto.
                lineas.append(
                    LineaCobro(
                        tipo=PLAN,
                        id_item=plan.id_plan,
                        nombre=plan.nombre,
                        precio_unitario=plan.precio,
                        cantidad=cantidad,
                        permite_descuento=plan.permite_descuento,
                        permite_pareja=plan.permite_pareja,
                        dia_semana=plan.dia_semana,
                        es_pase_de_un_dia=(plan.unidad_duracion == DIA
                                           and plan.duracion == 1),
                        tiene_entradas=bool(plan.dias_incluidos),
                    )
                )
            else:
                errores[f"item_{indice}"] = "Tipo de ítem desconocido."

        return lineas, errores

    # --- Cálculo ------------------------------------------------------

    def calcular(
        self, lineas: list[LineaCobro], descuento_porcentaje: Decimal = Decimal("0")
    ) -> Totales:
        """Calcula los totales de la factura.

        Los precios del catálogo YA INCLUYEN el IVA: son lo que el
        cliente paga en el mostrador. Así que el IVA se extrae del
        total, no se suma encima. Antes se hacía al revés y una
        mensualidad de $65 se facturaba en $74.75.

        El orden importa. Primero se redondea la base y el IVA sale
        por resta, nunca al revés: si se redondeara el IVA, base más
        IVA podría no dar el total y la factura no cuadraría al
        centavo. Con $10 al 15%: base 8.70 e IVA 1.30, que suman 10
        exacto. Calculándolo al revés darían 8.69 + 1.30 = 9.99.
        """
        subtotal = sum((l.subtotal for l in lineas), Decimal("0")).quantize(CENTAVO)

        if not self.permite_descuento(lineas):
            descuento_porcentaje = Decimal("0")

        descuento_monto = (subtotal * descuento_porcentaje / 100).quantize(CENTAVO)

        # Lo que el cliente paga: el precio de lista menos el descuento.
        total = (subtotal - descuento_monto).quantize(CENTAVO)

        iva_pct = self.iva_vigente()
        base = (total / (1 + iva_pct / 100)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
        iva = (total - base).quantize(CENTAVO)

        return Totales(
            subtotal=subtotal,
            descuento_porcentaje=descuento_porcentaje,
            descuento_monto=descuento_monto,
            base_imponible=base,
            iva_porcentaje=iva_pct,
            iva=iva,
            total=total,
        )

    def permite_descuento(self, lineas: list[LineaCobro]) -> bool:
        """Basta un ítem que no lo permita para bloquear toda la factura."""
        return all(l.permite_descuento for l in lineas)

    # --- Cobro --------------------------------------------------------

    def cobrar(self, formulario: dict, items: list[dict], id_empleado: int) -> int:
        lineas, errores = self._construir_lineas(items)

        if not lineas and not errores:
            errores["items"] = "Agrega al menos un ítem para cobrar."

        # Cliente
        id_cliente = None
        try:
            id_cliente = int(formulario.get("id_cliente") or 0)
        except (TypeError, ValueError):
            pass
        cliente = self.clientes.obtener(id_cliente) if id_cliente else None
        if cliente is None:
            errores["id_cliente"] = "Elige un cliente."

        # Consumidor final: la venta sin nombre.
        #
        # Sirve para el agua y la barra de cereal, que es cuando nadie
        # da la cédula. No sirve para una membresía: una membresía
        # tiene dueño, le abre el torniquete a alguien y necesita su
        # deslinde firmado. Colgada del consumidor final, el acceso
        # quedaría a nombre de nadie y lo podría usar cualquiera.
        anonimo = cliente is not None and cliente.es_sistema
        if anonimo:
            planes = [l.nombre for l in lineas if l.es_plan]
            if planes:
                errores["id_cliente"] = (
                    f"'{planes[0]}' le da acceso a una persona, así que "
                    "necesita saber a quién. Elija al cliente o créele "
                    "la ficha; el consumidor final es solo para "
                    "productos.")

        # Acompañantes: para quién es cada pase.
        #
        # Se leen antes de cobrar para poder avisar en la pantalla si
        # hay más personas que entradas. Las fichas se crean después,
        # ya dentro de la transacción del cobro: si el cobro falla, no
        # pueden quedar clientes sueltos de una venta que no ocurrió.
        acompaniantes = self._leer_acompaniantes(formulario)
        linea_varios = next(
            (l for l in lineas if l.es_plan and l.cantidad > 1), None)
        if acompaniantes:
            if linea_varios is None:
                errores["acompaniantes"] = (
                    "Hay personas anotadas pero la venta tiene un solo plan.")
            elif len(acompaniantes) >= linea_varios.cantidad:
                errores["acompaniantes"] = (
                    f"Anotó {len(acompaniantes)} personas además de quien "
                    f"paga, y compró {linea_varios.cantidad}. Agregue más o "
                    "quite personas.")
            for a in acompaniantes:
                if a.get("id_cliente") and cliente is not None \
                        and a["id_cliente"] == cliente.id_cliente:
                    errores["acompaniantes"] = (
                        "Quien paga ya recibe su pase: no hace falta "
                        "anotarlo también como acompañante.")

        # Un plan sin entradas no se puede guardar a medias.
        #
        # Con los pases, lo que nadie reclama queda como entradas
        # sueltas a nombre de quien pagó, y alguien las puede usar. Una
        # mensualidad no tiene entradas: si compra tres y nombra a una
        # persona, las otras dos no caben en ningún lado. Mejor pedirlo
        # antes de cobrar que perderlas despues.
        if linea_varios is not None and not linea_varios.tiene_entradas:
            sin_dueño = linea_varios.cantidad - len(acompaniantes) - 1
            if sin_dueño > 0:
                errores["acompaniantes"] = (
                    f"Compró {linea_varios.cantidad} '{linea_varios.nombre}'. "
                    f"Uno es de quien paga; diga para quién "
                    f"{'es el otro' if sin_dueño == 1 else f'son los otros {sin_dueño}'}.")

        # Pareja: solo si hay un plan que la permita
        linea_pareja = next((l for l in lineas if l.permite_pareja), None)
        cliente_pareja = None
        if linea_pareja is not None:
            try:
                id_pareja = int(formulario.get("id_cliente_pareja") or 0)
            except (TypeError, ValueError):
                id_pareja = 0
            cliente_pareja = self.clientes.obtener(id_pareja) if id_pareja else None
            if cliente_pareja is None:
                errores["id_cliente_pareja"] = (
                    f"'{linea_pareja.nombre}' es para dos personas: elige la segunda."
                )
            elif cliente is not None and cliente_pareja.id_cliente == cliente.id_cliente:
                errores["id_cliente_pareja"] = (
                    "La segunda persona debe ser distinta del titular."
                )

        # Planes atados a un día: la promo del jueves se podía cobrar
        # un lunes y nada se quejaba. No se bloquea, se avisa: el
        # gimnasio puede querer honrarla otro día, pero no por
        # descuido. El aviso se salta cuando ya se confirmó.
        if formulario.get("confirmar_dia") != "si":
            hoy = date.today().weekday()
            fuera = [l for l in lineas
                     if l.dia_semana is not None and l.dia_semana != hoy]
            if fuera:
                linea = fuera[0]
                errores["dia_semana"] = (
                    f"'{linea.nombre}' es solo para los "
                    f"{DIAS_SEMANA[linea.dia_semana]} y hoy es "
                    f"{DIAS_SEMANA[hoy]}. Si de todos modos se la quiere "
                    "dar, confirme para continuar."
                )

        # Un pase del día sobre una vigencia que sigue corriendo.
        #
        # Los planes se encadenan a propósito: quien renueva el mes antes
        # de que se le acabe no pierde los días que ya pagó. Aplicado al
        # pase del día eso da un resultado que nadie pidió. Tres pases
        # comprados hoy no quedan como tres entradas para usar cuando se
        # quiera, sino como tres días corridos: hoy, mañana y pasado.
        #
        # Quien compra tres pases casi siempre quiere venir tres días
        # distintos, no tres seguidos. Eso va a resolverlo el paquete de
        # entradas cuando el torniquete las descuente; mientras tanto,
        # que no pase de largo sin que nadie se entere.
        #
        # Se avisa y se deja cobrar, igual que con la promo atada a un
        # día: el gimnasio puede tener una razón, pero no por descuido.
        if formulario.get("confirmar_pase") != "si" and cliente is not None:
            pase = next((l for l in lineas if l.es_pase_de_un_dia), None)
            if pase is not None and cliente.fecha_fin is not None \
                    and cliente.fecha_fin >= date.today():
                errores["pase_encadenado"] = (
                    f"{cliente.nombre_completo} ya tiene acceso hasta el "
                    f"{cliente.fecha_fin.strftime('%d/%m/%Y')}. Otro "
                    f"'{pase.nombre}' no le suma una entrada suelta: le "
                    "corre la vigencia un día más, a continuación de la "
                    "que ya tiene. Si quiere venir en días separados, "
                    "conviene un paquete de pases. Confirme para "
                    "continuar de todos modos."
                )

        # Descuento
        descuento = Decimal("0")
        if formulario.get("aplica_descuento") == "on":
            descuento = _a_decimal(formulario.get("descuento_porcentaje"))
            if descuento is None or descuento < 0 or descuento > 100:
                errores["descuento_porcentaje"] = "El descuento debe ir entre 0 y 100."
                descuento = Decimal("0")
            elif lineas and not self.permite_descuento(lineas):
                bloqueantes = [l.nombre for l in lineas if not l.permite_descuento]
                errores["descuento_porcentaje"] = (
                    f"'{bloqueantes[0]}' no permite descuento, así que no se "
                    "puede aplicar a esta factura."
                )

        if errores:
            raise ErrorValidacion(errores)

        totales = self.calcular(lineas, descuento)

        # Forma de cobro
        fiar = formulario.get("forma_cobro") == "fiar"
        metodo = formulario.get("metodo_pago")
        monto_recibido = Decimal("0")

        if fiar:
            monto_recibido = _a_decimal(formulario.get("monto_recibido"), Decimal("0"))
            if monto_recibido is None or monto_recibido < 0:
                errores["monto_recibido"] = "El monto recibido no es válido."
            elif monto_recibido >= totales.total:
                errores["monto_recibido"] = (
                    "Si cubre el total, cobra completo en vez de fiar."
                )
            if monto_recibido and metodo not in METODOS_PAGO:
                errores["metodo_pago"] = "Elige con qué se recibió el abono."
        else:
            if metodo not in METODOS_PAGO:
                errores["metodo_pago"] = "Elige la forma de pago."

        if anonimo:
            # El tope.
            #
            # Se comprueba sobre el total con IVA y con el descuento
            # ya aplicado, que es el número que va a la factura y el
            # que el SRI mira.
            if totales.total > TOPE_CONSUMIDOR_FINAL:
                errores["id_cliente"] = (
                    f"Son ${totales.total}, y una venta a consumidor "
                    f"final llega hasta ${TOPE_CONSUMIDOR_FINAL:.2f}. "
                    "Pídale la cédula y elija o cree al cliente.")

            # Fiar a nadie.
            #
            # Una fiada es una deuda, y una deuda necesita a quién
            # cobrarle. Al consumidor final no se le puede reclamar:
            # quedaría en el listado de fiadas pendientes para
            # siempre, sin manera de saldarla.
            if fiar:
                errores["monto_recibido"] = (
                    "Al consumidor final no se le puede fiar: no hay a "
                    "quién cobrarle después. Cobre completo o elija al "
                    "cliente.")

        if errores:
            raise ErrorValidacion(errores)

        estado = PENDIENTE if fiar else EMITIDA
        saldo = (totales.total - monto_recibido).quantize(CENTAVO) if fiar else Decimal("0")

        # --- Transacción ---
        with obtener_cursor(commit=True) as cursor:
            numero = self.facturas.siguiente_numero(cursor)
            id_factura = self.facturas.crear(
                {
                    "numero_factura": numero,
                    "id_cliente": cliente.id_cliente,
                    "id_empleado": id_empleado,
                    # Una fiada sin abono inicial no tiene método todavía.
                    "metodo_pago": metodo if (not fiar or monto_recibido) else None,
                    "descuento_porcentaje": totales.descuento_porcentaje,
                    "iva_porcentaje": totales.iva_porcentaje,
                    "subtotal": totales.subtotal,
                    "iva": totales.iva,
                    "total": totales.total,
                    "estado": estado,
                    "saldo_pendiente": saldo,
                },
                cursor,
            )

            # Las fichas de los acompañantes se crean acá, dentro de
            # la transacción: si el cobro falla más abajo, no quedan
            # clientes sueltos de una venta que nunca ocurrió.
            ids_acompaniantes = self._resolver_acompaniantes(
                acompaniantes, id_empleado, cursor)

            clientes_tocados = set()

            for linea in lineas:
                self.facturas.agregar_detalle(
                    id_factura,
                    None if linea.es_plan else linea.id_item,
                    linea.id_item if linea.es_plan else None,
                    linea.cantidad,
                    linea.precio_unitario,
                    linea.subtotal,
                    cursor,
                )

                if linea.es_plan:
                    plan = self.planes.obtener(linea.id_item)

                    # Pases comprados para otras personas.
                    #
                    # Quien paga tres pases para él y dos amigos no
                    # compra tres entradas suyas: compra una para cada
                    # uno. El torniquete va a tener que dejar pasar a
                    # los tres, y para eso cada uno necesita su propia
                    # vigencia y su propia ficha.
                    #
                    # Las entradas que no se reparten se quedan con
                    # quien pagó.
                    repartidos = ids_acompaniantes if linea.cantidad > 1 else []
                    para_el_comprador = linea.cantidad - len(repartidos)

                    creadas = []
                    if para_el_comprador > 0:
                        creadas.append(
                            self._crear_membresia(plan, cliente.id_cliente,
                                                  id_factura, cursor,
                                                  para_el_comprador))
                        clientes_tocados.add(cliente.id_cliente)

                    for id_otro in repartidos:
                        self._crear_membresia(plan, id_otro, id_factura,
                                              cursor, 1)
                        clientes_tocados.add(id_otro)

                    if linea.permite_pareja and cliente_pareja is not None:
                        creadas.append(
                            self._crear_membresia(plan,
                                                  cliente_pareja.id_cliente,
                                                  id_factura, cursor,
                                                  linea.cantidad))
                        clientes_tocados.add(cliente_pareja.id_cliente)

                    if len(creadas) == 2:
                        self.membresias.enlazar_pareja(creadas[0], creadas[1], cursor)

            if fiar and monto_recibido > 0:
                self.facturas.registrar_abono(
                    id_factura, id_empleado, monto_recibido, metodo, cursor
                )

            for id_c in clientes_tocados:
                self.membresias.actualizar_cache_cliente(id_c, cursor)

            # ¿Esta persona venía de una clase de prueba?
            # La conversión se cuenta al pagar la primera membresía,
            # que es cuando entra el dinero, no al crearle la ficha.
            # Se busca por correo: el nombre se escribe de mil formas.
            convertido = None
            if clientes_tocados and cliente.correo:
                posible = self.posibles.pendiente_por_correo(cliente.correo)
                if posible is not None:
                    self.posibles.convertir(
                        posible.id_posible, cliente.id_cliente, cursor
                    )
                    convertido = posible

            # El comprobante electrónico: acá solo se reserva el
            # número y se calcula la clave de acceso, que no toca la
            # red. Va DENTRO de la transacción a propósito: si el
            # cobro se deshace, el número vuelve con él.
            #
            # Si falla, el cobro sigue. Una venta no se puede perder
            # porque la facturación electrónica tenga un problema:
            # queda sin comprobante y se resuelve después.
            try:
                clave = self.sri.reservar(cursor, id_factura)
                if clave is None and not self.sri.emite_este_sistema():
                    # Apagado a propósito: los comprobantes los emite
                    # otro sistema desde el Excel diario. Se anota,
                    # pero no es un problema que haya que revisar.
                    current_app.logger.info(
                        "La factura %s no se manda al SRI: los "
                        "comprobantes los emite el otro sistema.", numero,
                    )
                elif clave is None:
                    # No emitir tiene que DECIRSE. Antes se pasaba por
                    # acá en silencio y la factura salía sin
                    # comprobante sin que nada lo mencionara: desde
                    # afuera se ve igual que si estuviera roto.
                    current_app.logger.warning(
                        "SRI: la factura %s sale SIN comprobante "
                        "electrónico porque falta configuración. "
                        "Revise con: python -m scripts.sri_estado  "
                        "(y recuerde que el .env se lee al arrancar: "
                        "si lo editó, hay que reiniciar)", numero,
                    )
                else:
                    current_app.logger.info(
                        "SRI: factura %s con clave %s", numero, clave
                    )
            except Exception as error:  # noqa: BLE001
                current_app.logger.warning(
                    "SRI: no se pudo reservar comprobante para la factura "
                    "%s: %s", numero, error,
                )

        # Y el envío, ya fuera de la transacción y en segundo plano:
        # la pantalla de cobro no espera al SRI. Si no sale ahora, la
        # factura queda PENDIENTE y la toma el reintento.
        try:
            self.sri.emitir_en_segundo_plano(id_factura)
        except Exception as error:  # noqa: BLE001
            current_app.logger.warning(
                "SRI: no se pudo lanzar el envío de %s: %s", numero, error
            )

        self.bitacora.registrar(
            id_empleado,
            bit.FACTURA_EMITIDA,
            bit.FACTURA,
            id_factura,
            {
                "numero": numero,
                "cliente": cliente.nombre_completo,
                "total": str(totales.total),
                "estado": estado,
                "items": [f"{l.cantidad}x {l.nombre}" for l in lineas],
            },
        )

        if convertido is not None:
            self.bitacora.registrar(
                id_empleado,
                bit.POSIBLE_CONVERTIDO,
                bit.POSIBLE_CLIENTE,
                convertido.id_posible,
                {
                    "nombre": convertido.nombre_completo,
                    "correo": convertido.correo,
                    "coach": convertido.coach_nombre,
                    "factura": numero,
                },
            )

        # La constancia del pase, a quien no lo pago.
        #
        # Va despues de la transaccion y en segundo plano: un servidor
        # de correo lento no puede dejar al cajero esperando, y un
        # correo que no sale no puede deshacer una venta que ya se
        # cobro. Si falla, queda en la bitacora.
        if ids_acompaniantes:
            self._avisar_a_acompaniantes(
                ids_acompaniantes, cliente, id_empleado)

        return id_factura, convertido

    def _avisar_a_acompaniantes(self, ids, comprador, id_empleado) -> None:
        """Le dice a cada acompañante que tiene pase, y hasta cuándo.

        Solo a quien tenga correo registrado. No se le pide el correo a
        nadie en el mostrador solo para esto: quien no lo tenga se
        entera igual, porque vino con quien pagó.

        No es la factura. La factura es una sola y va a nombre del
        comprador; esto es la constancia de que a esta persona le toca
        una entrada, que es lo que evita la discusión de "pagué tres y
        solo dejaron pasar a dos".
        """
        from app.services.correo_service import (
            CorreoNoConfigurado, ServicioCorreo)

        servicio = ServicioCorreo()
        if not servicio.configurado():
            return

        destinatarios, datos = [], None
        with obtener_cursor() as cursor:
            for id_otro in ids:
                cursor.execute(
                    """SELECT c.nombre, c.correo, m.fecha_inicio, m.fecha_fin,
                              m.dias_totales, p.nombre AS plan_nombre
                         FROM membresias m
                         JOIN clientes c ON c.id_cliente = m.id_cliente
                         JOIN planes_membresia p ON p.id_plan = m.id_plan
                        WHERE m.id_cliente = %s AND m.estado = 'ACTIVA'
                     ORDER BY m.id_membresia DESC LIMIT 1""", (id_otro,))
                fila = cursor.fetchone()
                if fila is None or not (fila["correo"] or "").strip():
                    continue
                destinatarios.append({"correo": fila["correo"],
                                      "nombre": fila["nombre"]})
                datos = fila

        if not destinatarios:
            return

        dias = (datos["fecha_fin"] - datos["fecha_inicio"]).days + 1
        try:
            servicio.enviar_aviso(
                destinatarios=destinatarios,
                asunto="Su pase en Totem Climb Gym",
                plantilla="pase_habilitado",
                contexto={
                    "quien_pago": comprador.nombre_completo,
                    "plan_nombre": datos["plan_nombre"],
                    "fecha_texto": datos["fecha_inicio"].strftime("%d/%m/%Y"),
                    "fecha_fin_texto": datos["fecha_fin"].strftime("%d/%m/%Y"),
                    "dias": dias,
                    "entradas": datos["dias_totales"],
                },
                id_empleado=id_empleado,
            )
        except (CorreoNoConfigurado, ValueError):
            # Que no salga el aviso no puede tumbar una venta cobrada.
            pass

    @staticmethod
    def _leer_acompaniantes(formulario: dict) -> list[dict]:
        """Las personas para las que se compraron los otros pases.

        Vienen de la pantalla como JSON. Cada una es una ficha que ya
        existe (id_cliente) o una persona nueva (nombre y cédula).
        """
        crudo = (formulario.get("acompaniantes_json") or "").strip()
        if not crudo or crudo == "[]":
            return []
        try:
            lista = json.loads(crudo)
        except ValueError:
            return []
        limpios = []
        for a in lista if isinstance(lista, list) else []:
            if not isinstance(a, dict):
                continue
            if a.get("id_cliente"):
                try:
                    limpios.append({"id_cliente": int(a["id_cliente"])})
                except (TypeError, ValueError):
                    continue
            elif (a.get("nombre") or "").strip():
                limpios.append({
                    "nombre": str(a["nombre"]).strip(),
                    "apellido": str(a.get("apellido") or "").strip(),
                    "cedula": str(a.get("cedula") or "").strip() or None,
                    # Opcional: si lo dan, reciben la constancia de su
                    # pase. No se lo pide nadie en el mostrador.
                    "correo": str(a.get("correo") or "").strip() or None,
                })
        return limpios

    def _resolver_acompaniantes(self, acompaniantes: list[dict],
                                id_empleado: int, cursor) -> list[int]:
        """Devuelve el id de cada acompañante, creando al que no exista.

        La ficha del que no está registrado se crea con lo mínimo:
        nombre, apellido y cédula si la dio. Sin celular ni correo, que
        es lo que el alta normal exige a un adulto.

        Eso es a propósito. Quien llega con dos amigos a escalar no se
        va a quedar media hora en el mostrador dictando correos, y una
        ficha incompleta sirve igual para lo que hace falta hoy: que
        quede constancia de quién escaló, y que el torniquete tenga a
        quién dejar pasar. El resto se completa cuando vuelvan.
        """
        ids = []
        for a in acompaniantes:
            if a.get("id_cliente"):
                ids.append(a["id_cliente"])
                continue
            ids.append(self.clientes.crear({
                "nombre": a["nombre"],
                "apellido": a["apellido"] or "—",
                "cedula": a["cedula"],
                "correo": a.get("correo"),
            }, cursor))
        return ids

    def _crear_membresia(self, plan, id_cliente: int, id_factura: int, cursor,
                         cantidad: int = 1) -> int:
        """Crea la vigencia de un plan para un cliente.

        Si el cliente todavía tiene una membresía activa, la nueva empieza
        el día en que termina esa, para no quitarle los días pagados.

        Comprar varios no crea varias membresías encadenadas una detrás de
        otra, sino UNA sola con todas las entradas juntas. Siete pases del
        día son siete entradas, no siete días corridos: el socio elige
        cuándo usarlas y el torniquete las va descontando.

        La ventana de vigencia también se multiplica. Mientras el
        torniquete no descuente nada, esa ventana es lo único que
        controla el acceso, así que estirarla más que lo comprado seria
        regalar dias.
        """
        hoy = date.today()
        fin_actual = self.membresias.fin_vigencia_actual(id_cliente, cursor)
        inicio = fin_actual if (fin_actual and fin_actual >= hoy) else hoy

        cantidad = max(1, int(cantidad))
        # La cantidad son PERSONAS, nunca duración.
        #
        # Cinco pases son cinco personas entrando hoy, y dos paquetes
        # de cinco son dos personas con cinco entradas cada una. La
        # duración la decide el plan y solo el plan.
        #
        # Esto no es una convención arbitraria: el catálogo ya tiene un
        # producto por cada duración. "Senior 3 meses" cuesta $145 y la
        # mensualidad $65, así que cobrar tres mensualidades como tres
        # meses le cobraría $195 al cliente por lo que el gimnasio
        # vende a $145. La cantidad como duración compite con el propio
        # catálogo y cobra de más.
        if plan.unidad_duracion == MES:
            fin = sumar_meses(inicio, plan.duracion)
        else:
            # El último día es el día que se compró, no el siguiente.
            #
            # Antes era inicio + duracion, y como el acceso se decide
            # con fecha_fin >= CURRENT_DATE, un pase de un día valía dos:
            # el que se compró y el de mañana. Quien pagaba diez dólares
            # a las cinco de la tarde podía volver al otro día a las
            # diez de la mañana sin pagar.
            fin = inicio + timedelta(days=plan.duracion - 1)

        # Las entradas vienen del plan; si no las trae, no es un pase.
        dias = (plan.dias_incluidos * cantidad
                if plan.dias_incluidos else plan.dias_incluidos)

        return self.membresias.crear(
            {
                "id_cliente": id_cliente,
                "id_plan": plan.id_plan,
                "id_factura": id_factura,
                "fecha_inicio": inicio,
                "fecha_fin": fin,
                "dias_totales": dias,
                "dias_restantes": dias,
            },
            cursor,
        )
