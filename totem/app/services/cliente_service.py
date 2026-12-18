"""Servicio de clientes: validaciones y reglas de negocio.

Reglas que viven aquí:
  * La cédula es opcional, pero si se da debe ser válida y no estar
    repetida.
  * Un menor a cargo se crea como cliente ligado a su representante, en
    la misma transacción que este.
  * Toda alta y edición queda registrada en la bitácora.
"""

from datetime import date, datetime

from app.db import obtener_cursor
from app.models.cliente import Cliente
from app.repositories.cliente_repo import ClienteRepositorio
from app.services import bitacora_service as bit
from app.services.bitacora_service import BitacoraService
from app.services.correo_dominio import dominio_de, dominio_recibe_correo
from app.services.validaciones import (
    ErrorValidacion,
    limpiar,
    solo_digitos,
    validar_cedula,
    validar_celular,
    validar_correo,
    validar_fecha_nacimiento,
)

GENEROS = ("MASCULINO", "FEMENINO", "OTRO")

# Los ocho grupos reales, y nada mas. En la planilla de la que salieron
# estos datos el mismo grupo llego escrito de once formas ('O+', '0+'
# con cero, 'ORh +', 'O positivo'...), y asi no sirve para lo unico
# para lo que se guarda: que alguien lo lea rapido en una emergencia.
# Se acepta vacio porque hay familias que no lo saben, y un dato
# desconocido tiene que poder quedar en blanco.
TIPOS_SANGRE = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")

# Que es el representante del menor. Va en la ficha del menor, no en
# la del representante: cada chico tiene uno solo.
PARENTESCOS = ("MADRE", "PADRE", "HERMANO", "HERMANA", "TIA", "TIO",
               "ABUELA", "ABUELO", "OTRO")
ETIQUETA_PARENTESCO = {
    "MADRE": "Madre", "PADRE": "Padre", "HERMANO": "Hermano",
    "HERMANA": "Hermana", "TIA": "Tía", "TIO": "Tío",
    "ABUELA": "Abuela", "ABUELO": "Abuelo", "OTRO": "Otro",
}

# Campos que se comparan para anotar qué cambió en una edición.
CAMPOS_AUDITABLES = (
    "nombre",
    "apellido",
    "cedula",
    "fecha_nacimiento",
    "correo",
    "telefono",
    "genero",
    "contacto_emergencia",
    "referencia",
    "seguro_nombre",
    "seguro_numero",
    "id_representante",
    "tipo_sangre",
    "direccion",
    "parentesco_representante",
)


class ClienteService:

    def __init__(
        self,
        repositorio: ClienteRepositorio | None = None,
        bitacora: BitacoraService | None = None,
    ):
        self.repositorio = repositorio or ClienteRepositorio()
        self.bitacora = bitacora or BitacoraService()

    # --- Validación ---------------------------------------------------

    def _normalizar(self, datos: dict, prefijo: str = "") -> dict:
        """Limpia el formulario y lo deja listo para guardar."""
        def campo(nombre):
            return limpiar(datos.get(prefijo + nombre))

        normalizado = {
            "nombre": campo("nombre"),
            "apellido": campo("apellido"),
            "cedula": solo_digitos(campo("cedula") or "") or None,
            "fecha_nacimiento": campo("fecha_nacimiento"),
            "correo": (campo("correo") or "").lower() or None,
            "telefono": solo_digitos(campo("telefono") or "") or None,
            "genero": campo("genero"),
            "contacto_emergencia": solo_digitos(campo("contacto_emergencia") or "")
            or None,
            "referencia": campo("referencia"),
            "seguro_nombre": campo("seguro_nombre"),
            "seguro_numero": campo("seguro_numero"),
            "tipo_sangre": (campo("tipo_sangre") or "").upper() or None,
            "direccion": campo("direccion") or None,
            "parentesco_representante":
                (campo("parentesco_representante") or "").upper() or None,
        }

        fecha = normalizado["fecha_nacimiento"]
        if isinstance(fecha, str) and fecha:
            try:
                normalizado["fecha_nacimiento"] = datetime.strptime(
                    fecha, "%Y-%m-%d"
                ).date()
            except ValueError:
                normalizado["fecha_nacimiento"] = "__invalida__"

        return normalizado

    def _validar(
        self,
        datos: dict,
        excluir_id: int | None = None,
        es_menor: bool = False,
    ) -> dict[str, str]:
        errores: dict[str, str] = {}

        if not datos.get("nombre"):
            errores["nombre"] = "El nombre es obligatorio."
        if not datos.get("apellido"):
            errores["apellido"] = "El apellido es obligatorio."

        fecha = datos.get("fecha_nacimiento")
        if fecha == "__invalida__":
            errores["fecha_nacimiento"] = "La fecha no tiene un formato válido."
        elif isinstance(fecha, date):
            problema = validar_fecha_nacimiento(fecha)
            if problema:
                errores["fecha_nacimiento"] = problema

        cedula = datos.get("cedula")
        if cedula:
            if not validar_cedula(cedula):
                errores["cedula"] = "La cédula debe tener 10 dígitos."
            elif self.repositorio.cedula_ocupada(cedula, excluir_id):
                errores["cedula"] = "Ya existe un cliente con esa cédula."

        correo = datos.get("correo")
        if correo:
            if not validar_correo(correo):
                errores["correo"] = "El correo no tiene un formato válido."
            elif not dominio_recibe_correo(dominio_de(correo)):
                # El dominio no existe o no recibe correo: lo que se
                # mande ahí no le llega a nadie. Si el DNS no responde
                # esta función devuelve True y el correo pasa.
                errores["correo"] = (
                    f"El dominio «{dominio_de(correo)}» no recibe correo. "
                    "Revise que esté bien escrito."
                )

        telefono = datos.get("telefono")
        if telefono and not validar_celular(telefono):
            errores["telefono"] = "El celular debe tener 10 dígitos y empezar en 09."

        contacto = datos.get("contacto_emergencia")
        if contacto and not validar_celular(contacto):
            errores["contacto_emergencia"] = (
                "El celular del contacto debe tener 10 dígitos y empezar en 09."
            )

        genero = datos.get("genero")
        if genero and genero not in GENEROS:
            errores["genero"] = "Selecciona una opción válida."

        # La lista desplegable es comodidad de pantalla, no una garantia:
        # cualquiera puede mandar otro valor. La base tiene su propia
        # restriccion, pero un error crudo de PostgreSQL no le dice nada
        # a quien esta en el mostrador.
        sangre = datos.get("tipo_sangre")
        if sangre and sangre not in TIPOS_SANGRE:
            errores["tipo_sangre"] = (
                f"'{sangre}' no es un grupo sanguíneo. Si no lo sabe, "
                "déjelo en blanco.")

        parentesco = datos.get("parentesco_representante")
        if parentesco and parentesco not in PARENTESCOS:
            errores["parentesco_representante"] = "Selecciona una opción válida."
        if parentesco and not es_menor:
            errores["parentesco_representante"] = (
                "El parentesco es del menor con su representante; un "
                "titular no lo lleva.")

        # A un titular se le pide forma de contacto; a un menor no, porque
        # se contacta a través de su representante.
        if not es_menor and not datos.get("telefono") and not datos.get("correo"):
            errores["telefono"] = "Registra al menos un celular o un correo."

        return errores

    # --- Operaciones --------------------------------------------------

    def crear(
        self,
        datos_formulario: dict,
        menores: list[dict],
        id_empleado: int,
    ) -> int:
        """Da de alta un cliente y, si los hay, sus menores a cargo.

        Todo ocurre en una sola transacción: si falla un menor, no queda
        el representante a medias.
        """
        titular = self._normalizar(datos_formulario)
        errores = self._validar(titular)

        menores_normalizados = []
        for indice, menor in enumerate(menores):
            datos_menor = self._normalizar(menor)
            if not datos_menor["nombre"] and not datos_menor["apellido"]:
                continue  # tarjeta vacía: se ignora
            for campo, mensaje in self._validar(datos_menor, es_menor=True).items():
                errores[f"menor_{indice}_{campo}"] = mensaje
            menores_normalizados.append(datos_menor)

        if errores:
            raise ErrorValidacion(errores)

        with obtener_cursor(commit=True) as cursor:
            id_cliente = self.repositorio.crear(titular, cursor=cursor)
            for datos_menor in menores_normalizados:
                datos_menor["id_representante"] = id_cliente
                self.repositorio.crear(datos_menor, cursor=cursor)

        self.bitacora.registrar(
            id_empleado,
            bit.CLIENTE_CREADO,
            bit.CLIENTE,
            id_cliente,
            {
                "nombre": titular["nombre"] + " " + titular["apellido"],
                "menores_registrados": len(menores_normalizados),
            },
        )
        return id_cliente

    def corregir_identificacion(
        self, id_cliente: int, cedula: str, id_empleado: int
    ) -> None:
        """Cambia solo la cédula o RUC del cliente.

        Existe para la pantalla de una factura que el SRI rechazó por
        la identificación del comprador. Ahí hace falta corregir ese
        dato y nada más, y mandar al formulario completo del cliente
        obliga a salir de la factura, buscarlo, volver y acordarse de
        reemitir.

        No usa actualizar(): aquel espera el formulario entero y lo
        normaliza, así que pasarle solo la cédula borraría el resto de
        la ficha. Las validaciones sí son las mismas.
        """
        actual = self.repositorio.obtener(id_cliente)
        if actual is None:
            raise ValueError("El cliente no existe.")

        cedula = solo_digitos(cedula or "") or None
        if not cedula:
            raise ErrorValidacion(
                {"cedula": "Escriba la cédula o el RUC del cliente."}
            )
        if not validar_cedula(cedula):
            raise ErrorValidacion({
                "cedula": "La cédula debe tener 10 dígitos.",
            })
        if self.repositorio.cedula_ocupada(cedula, id_cliente):
            raise ErrorValidacion(
                {"cedula": "Ya existe otro cliente con esa cédula."}
            )

        if cedula == (actual.cedula or ""):
            return  # no hay nada que cambiar

        with obtener_cursor(commit=True) as cursor:
            cursor.execute(
                "UPDATE clientes SET cedula = %s WHERE id_cliente = %s",
                (cedula, id_cliente),
            )

        self.bitacora.registrar(
            id_empleado, bit.CLIENTE_EDITADO, bit.CLIENTE, id_cliente,
            {"cedula": {"antes": actual.cedula or "", "ahora": cedula}},
        )

    def actualizar(
        self, id_cliente: int, datos_formulario: dict, id_empleado: int
    ) -> None:
        actual = self.repositorio.obtener(id_cliente)
        if actual is None:
            raise ValueError("El cliente no existe.")
        # La ficha del consumidor final no se edita: renombrarla o
        # ponerle una cédula rompería las ventas que ya cuelgan de
        # ella. No sale en el listado, pero la URL se puede escribir a
        # mano, y el candado tiene que estar donde se guarda.
        if actual.es_sistema:
            raise ValueError(
                "El consumidor final es una ficha del sistema y no se "
                "edita."
            )

        datos = self._normalizar(datos_formulario)
        es_menor = actual.tiene_representante
        errores = self._validar(datos, excluir_id=id_cliente, es_menor=es_menor)
        if errores:
            raise ErrorValidacion(errores)

        cambios = self._diferencias(actual, datos)
        self.repositorio.actualizar(id_cliente, datos)

        # Si le corrigieron el correo, la marca de rebote ya no
        # corresponde: era de la dirección vieja. Dejarla puesta haría
        # que alguien le vuelva a preguntar por un correo que ya se
        # arregló.
        if (actual.correo or "") != (datos.get("correo") or ""):
            from app.services.rebote_service import ReboteService

            ReboteService.limpiar_marca(id_cliente)

        if cambios:
            self.bitacora.registrar(
                id_empleado,
                bit.CLIENTE_EDITADO,
                bit.CLIENTE,
                id_cliente,
                {"cambios": cambios},
            )

    def quitar_representante(self, id_cliente: int, id_empleado: int) -> None:
        """Desliga a un cliente de su representante.

        Se usa cuando un menor cumple 18 y pasa a ser titular por su
        cuenta. Es poco frecuente y vive en el perfil del propio menor.
        """
        actual = self.repositorio.obtener(id_cliente)
        if actual is None:
            raise ValueError("El cliente no existe.")
        if not actual.tiene_representante:
            return

        self.repositorio.actualizar(id_cliente, {"id_representante": None})
        self.bitacora.registrar(
            id_empleado,
            bit.CLIENTE_EDITADO,
            bit.CLIENTE,
            id_cliente,
            {
                "cambios": {
                    "id_representante": {
                        "antes": actual.representante_nombre,
                        "despues": None,
                    }
                },
                "motivo": "Quitar representante (mayoría de edad)",
            },
        )

    def _diferencias(self, actual: Cliente, nuevos: dict) -> dict:
        """Compara el estado anterior con el nuevo, para la bitácora."""
        cambios = {}
        for campo in CAMPOS_AUDITABLES:
            if campo not in nuevos:
                continue
            antes, despues = getattr(actual, campo, None), nuevos[campo]
            if isinstance(antes, date):
                antes = antes.isoformat()
            if isinstance(despues, date):
                despues = despues.isoformat()
            if antes != despues:
                cambios[campo] = {"antes": antes, "despues": despues}
        return cambios

    # --- Consultas ----------------------------------------------------

    def listar(self, busqueda=None, filtro="todos", pagina=1, por_pagina=20):
        clientes = self.repositorio.listar(busqueda, filtro, pagina, por_pagina)
        total = self.repositorio.contar(busqueda, filtro)
        return clientes, total

    def obtener(self, id_cliente: int) -> Cliente | None:
        return self.repositorio.obtener(id_cliente)

    def consumidor_final(self) -> Cliente | None:
        return self.repositorio.consumidor_final()

    def menores_de(self, id_representante: int) -> list[Cliente]:
        return self.repositorio.menores_de(id_representante)

    def conteos(self) -> dict[str, int]:
        return self.repositorio.contar_por_filtro()
