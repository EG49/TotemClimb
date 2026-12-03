"""Normaliza la planilla de juveniles contra la estructura de la base.

Que hace
--------
La planilla sale de un formulario de Google, donde cada familia escribio
a mano. Eso deja la informacion util pero no cargable: 'Madre', 'Mamá',
'MAMA' y 'mamá' son la misma cosa escrita de cuatro formas, y el tipo de
sangre llego de diecinueve maneras distintas para ocho valores reales.

El guion no carga nada. Produce un archivo para revisar, con tres hojas:

  Clientes        los menores, ya normalizados y listos para cargar
  Representantes  los padres, sin repetir, con los hijos de cada uno
  Revisar         lo que una persona tiene que decidir

Esa ultima hoja es la razon de ser del guion. Lo que una maquina puede
arreglar sin riesgo, lo arregla; lo que no, lo señala en vez de
adivinar. Una cedula mal escrita corregida a ojo es peor que una cedula
vacia, porque la vacia se nota y la inventada no.

Uso:  python scripts/normalizar_juveniles.py entrada.xlsx salida.xlsx
"""
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date, datetime

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

COLUMNAS = ("nom1 nom2 ape1 ape2 cedula genero nacimiento correo telefono "
            "sangre direccion parentesco representante correo_rep "
            "telefono_rep").split()

# --- Parentesco -------------------------------------------------------
# Lo que escribio cada familia, llevado a un valor unico. Se agrupa por
# la palabra, no por la forma de escribirla.
PARENTESCO = {
    "madre": "MADRE", "mama": "MADRE", "madre y representante": "MADRE",
    "padre": "PADRE", "papa": "PADRE",
    "hermano mayor": "HERMANO", "hermano": "HERMANO", "hermana": "HERMANA",
    "tia": "TIA", "tio": "TIO",
    "abuela": "ABUELA", "abuelo": "ABUELO",
}

# --- Tipo de sangre ---------------------------------------------------
GRUPOS = ("AB", "A", "B", "O")
SIN_DATO = {"no se", "nose", "n/r", "n|r", "nr", "no sabe", "desconoce", ""}


def sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto)
                   if unicodedata.category(c) != "Mn")


def limpiar(valor) -> str:
    if valor is None:
        return ""
    return re.sub(r"\s+", " ", str(valor)).strip()


# Lo que la gente escribe en un campo obligatorio que no le aplica.
# Sin esto, 'No tiene' en el segundo nombre termina formando parte del
# nombre: 'Piero No Tiene Marotti'. Entra sin error y queda asi para
# siempre en las facturas.
RELLENO = re.compile(r"^(no\s*tiene|ningun[oa]?|n[./\\-]?a\.?|n[./\\-]?r\.?|"
                     r"no\s*aplica|sin\s*\w+|no|s/?n|[-_.·x]+)$", re.I)


def nombre_propio(texto: str) -> str:
    """'JASLENE FERNANDA' -> 'Jaslene Fernanda', respetando de/la/del."""
    bruto = limpiar(texto)
    if RELLENO.match(sin_tildes(bruto)):
        return ""
    menores = {"de", "del", "la", "las", "los", "y", "da", "di"}
    palabras = []
    for i, p in enumerate(bruto.lower().split()):
        palabras.append(p if (i and p in menores) else p.capitalize())
    return " ".join(palabras)


def normalizar_parentesco(texto: str):
    clave = sin_tildes(limpiar(texto).lower())
    if clave in PARENTESCO:
        return PARENTESCO[clave], None
    for palabra, valor in PARENTESCO.items():
        if palabra in clave:
            return valor, None
    return None, f"parentesco no reconocido: '{texto}'"


def normalizar_sangre(texto: str):
    """Devuelve (valor, aviso). Lo que no se entiende queda vacio."""
    bruto = limpiar(texto)
    clave = sin_tildes(bruto.lower()).replace(" ", "")
    if clave in SIN_DATO:
        return None, None                      # declarado desconocido
    # El cero por la letra O es el error mas comun de todos.
    clave = clave.replace("0", "o")
    signo = None
    if re.search(r"(\+|positivo|pos\b)", clave):
        signo = "+"
    elif re.search(r"(-|negativo|neg\b)", clave):
        signo = "-"
    cuerpo = re.sub(r"(rh|\+|-|positivo|negativo|pos|neg)", "", clave).upper()
    grupo = next((g for g in GRUPOS if cuerpo.startswith(g)), None)
    if grupo and signo:
        return f"{grupo}{signo}", None
    if signo and not grupo:
        return None, f"dice solo el signo, falta el grupo: '{bruto}'"
    return None, f"tipo de sangre no reconocido: '{bruto}'"


def digito_verificador(cedula: str) -> bool:
    """Modulo 10 de la cedula ecuatoriana.

    No se exige que el tercer digito sea menor que 6: esa regla quedo
    vieja y rechaza cedulas recientes perfectamente validas, que es
    justo lo que tienen los niños de esta planilla.
    """
    if not cedula.isdigit() or len(cedula) != 10:
        return False
    provincia = int(cedula[:2])
    if not (1 <= provincia <= 24 or provincia == 30):
        return False
    total = 0
    for i, d in enumerate(cedula[:9]):
        n = int(d) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return (10 - total % 10) % 10 == int(cedula[9])


def normalizar_cedula(texto: str):
    """Devuelve (cedula, estado, aviso).

    El estado importa tanto como el numero. Una cedula vacia porque la
    familia no la dio y una cedula vacia porque la que dieron estaba
    mal se ven identicas en una columna, y no son lo mismo: la primera
    se puede cargar, la segunda no, porque hay un dato equivocado
    esperando a que alguien lo averigue.

    El valor original nunca se descarta. Se corrige en la misma fila,
    no leyendo una frase en otra hoja y volviendo a teclear.
    """
    bruto = limpiar(texto)
    if not bruto:
        return None, "sin dato", None
    solo_digitos = re.sub(r"\D", "", bruto)
    aviso_formato = f"venia como '{bruto}'" if solo_digitos != bruto else None
    if len(solo_digitos) != 10:
        return (None, "CORREGIR",
                f"la cedula tiene {len(solo_digitos)} digitos: '{bruto}'")
    if not digito_verificador(solo_digitos):
        return (None, "CORREGIR",
                f"la cedula no pasa el digito verificador: '{bruto}'")
    return solo_digitos, "ok", aviso_formato


def normalizar_telefono(texto: str):
    solo = re.sub(r"\D", "", limpiar(texto))
    if not solo:
        return None, None
    if solo.startswith("593"):
        solo = "0" + solo[3:]
    if len(solo) == 9 and solo.startswith("9"):
        solo = "0" + solo
    if len(solo) not in (9, 10):
        return solo, f"telefono con {len(solo)} digitos: '{texto}'"
    return solo, None


def edad_a(nacimiento, hoy):
    if not isinstance(nacimiento, date):
        return None
    return hoy.year - nacimiento.year - (
        (hoy.month, hoy.day) < (nacimiento.month, nacimiento.day))


def partir_representante(completo: str, apellidos_del_menor: str):
    """Separa el nombre del representante en nombre y apellido.

    La planilla pide el representante en una sola casilla, y la base
    necesita las dos partes. En un nombre como 'Manuel Jesus Melena' no
    hay forma de saber por la forma cual es cual: 'Jesus' puede ser
    segundo nombre o primer apellido.

    La pista buena es el menor: un representante casi siempre comparte
    apellido con el chico. Se busca la primera palabra que coincida con
    alguno de los apellidos del menor, y ahi empieza el apellido.

    Lo que no coincide no se adivina. Un apellido partido mal queda en
    las facturas y en los correos, y nadie lo revisa despues.
    """
    completo = limpiar(completo)
    if not completo:
        return None, None, None
    palabras = completo.split()
    if len(palabras) < 2:
        return (None, None,
                f"el representante '{completo}' no tiene nombre y apellido "
                "separables")
    del_menor = {sin_tildes(a.lower()) for a in apellidos_del_menor.split()}
    for i in range(1, len(palabras)):
        if sin_tildes(palabras[i].lower()) in del_menor:
            return " ".join(palabras[:i]), " ".join(palabras[i:]), None
    # Sin apellido en comun: puede ser legitimo (un padrastro, una tia
    # por el otro lado) o puede ser que la familia escribio todo junto.
    return (None, None,
            f"el representante '{completo}' no comparte apellido con "
            f"'{apellidos_del_menor}': indique donde termina el nombre")


def leer(ruta):
    hoja = openpyxl.load_workbook(ruta, data_only=True).active
    filas = []
    for numero, fila in enumerate(hoja.iter_rows(min_row=2, values_only=True),
                                  start=2):
        if any(c is not None and str(c).strip() for c in fila):
            filas.append((numero, dict(zip(COLUMNAS, fila))))
    return filas


def procesar(filas):
    hoy = date.today()
    clientes, revisar = [], []
    por_cedula, por_persona = defaultdict(list), defaultdict(list)

    for numero, cruda in filas:
        def avisar(texto, gravedad="revisar"):
            revisar.append({"fila": numero, "quien": quien,
                            "gravedad": gravedad, "detalle": texto})

        nombre = " ".join(x for x in (nombre_propio(cruda["nom1"]),
                                      nombre_propio(cruda["nom2"])) if x)
        apellido = " ".join(x for x in (nombre_propio(cruda["ape1"]),
                                        nombre_propio(cruda["ape2"])) if x)
        quien = f"{nombre} {apellido}".strip()

        nacimiento = cruda["nacimiento"]
        if isinstance(nacimiento, datetime):
            nacimiento = nacimiento.date()
        edad = edad_a(nacimiento, hoy)

        cedula, estado_cedula, aviso = normalizar_cedula(cruda["cedula"])
        if aviso and cedula is None:
            avisar(aviso, "decision")
        elif aviso:
            avisar(aviso, "corregido")

        sangre, aviso = normalizar_sangre(cruda["sangre"])
        if aviso:
            avisar(aviso, "decision")

        parentesco, aviso = normalizar_parentesco(cruda["parentesco"])
        if aviso:
            avisar(aviso, "decision")

        telefono, aviso = normalizar_telefono(cruda["telefono"])
        if aviso:
            avisar(aviso, "revisar")
        telefono_rep, _ = normalizar_telefono(cruda["telefono_rep"])

        correo = limpiar(cruda["correo"]).lower() or None
        correo_rep = limpiar(cruda["correo_rep"]).lower() or None

        if edad is not None and edad >= 18:
            avisar(f"ya tiene {edad} años: deberia ser titular, no menor "
                   "a cargo", "decision")
        if edad is not None and edad > 25:
            avisar(f"la edad ({edad}) no corresponde a un juvenil; "
                   "revise la fecha de nacimiento", "decision")

        registro = {
            "fila": numero, "nombre": nombre, "apellido": apellido,
            "cedula": cedula,
            # Lo que escribio la familia, tal cual. Se conserva aunque
            # no sirva: es el unico rastro de que ahi habia un dato, y
            # sin el la correccion se hace de memoria.
            "cedula_original": limpiar(cruda["cedula"]) or None,
            "estado_cedula": estado_cedula,
            "genero": limpiar(cruda["genero"]).upper() or None,
            "fecha_nacimiento": nacimiento, "edad": edad,
            "correo": correo, "telefono": telefono,
            "tipo_sangre": sangre,
            "direccion": limpiar(cruda["direccion"]) or None,
            "parentesco": parentesco,
            "representante": nombre_propio(cruda["representante"]),
            "correo_rep": correo_rep, "telefono_rep": telefono_rep,
            "contacto_emergencia": telefono_rep,
        }
        clientes.append(registro)
        if cedula:
            por_cedula[cedula].append(registro)
        # Para detectar al mismo chico cargado dos veces aunque no traiga
        # cedula: ahi la restriccion de la base no lo atrapa.
        por_persona[(sin_tildes(nombre.lower()), sin_tildes(apellido.lower()),
                     nacimiento)].append(registro)

    for cedula, repetidos in por_cedula.items():
        if len(repetidos) > 1:
            filas_r = ", ".join(str(r["fila"]) for r in repetidos)
            revisar.append({
                "fila": filas_r, "quien": repetidos[0]["nombre"] + " " +
                repetidos[0]["apellido"], "gravedad": "decision",
                "detalle": f"misma cedula {cedula} en varias filas; la base "
                           "la exige unica y va a rechazar la carga"})
    for _, repetidos in por_persona.items():
        if len(repetidos) > 1 and not repetidos[0]["cedula"]:
            filas_r = ", ".join(str(r["fila"]) for r in repetidos)
            revisar.append({
                "fila": filas_r, "quien": repetidos[0]["nombre"] + " " +
                repetidos[0]["apellido"], "gravedad": "decision",
                "detalle": "mismo nombre y misma fecha de nacimiento, y sin "
                           "cedula: la base NO lo va a rechazar y quedaria "
                           "cargado dos veces"})

    for r in clientes:
        nombre_r, apellido_r, aviso = partir_representante(
            r["representante"], r["apellido"])
        r["nombre_rep"], r["apellido_rep"] = nombre_r, apellido_r
        if aviso:
            revisar.append({"fila": r["fila"],
                            "quien": f"{r['nombre']} {r['apellido']}",
                            "gravedad": "decision", "detalle": aviso})

    # --- Representantes, sin repetir ---
    representantes = {}
    for r in clientes:
        clave = sin_tildes(r["representante"].lower())
        if not clave:
            continue
        if clave not in representantes:
            representantes[clave] = {
                "nombre_completo": r["representante"],
                "nombre": r.get("nombre_rep"), "apellido": r.get("apellido_rep"),
                "correo": r["correo_rep"], "telefono": r["telefono_rep"],
                "a_cargo": []}
        representantes[clave]["a_cargo"].append(
            f"{r['nombre']} {r['apellido']}")
    return clientes, list(representantes.values()), revisar


def escribir(clientes, representantes, revisar, salida):
    libro = openpyxl.Workbook()
    titulo = Font(bold=True, color="FFFFFF")
    fondo = PatternFill("solid", fgColor="2B3210")
    rojo = PatternFill("solid", fgColor="F8D7DA")
    amarillo = PatternFill("solid", fgColor="FFF3CD")

    def encabezar(hoja, columnas):
        hoja.append(columnas)
        for celda in hoja[1]:
            celda.font = titulo
            celda.fill = fondo
            celda.alignment = Alignment(vertical="center")
        hoja.freeze_panes = "A2"

    h = libro.active
    h.title = "Clientes"
    campos = ["fila", "nombre", "apellido", "cedula", "estado_cedula",
              "cedula_original", "genero", "fecha_nacimiento", "edad",
              "correo", "telefono", "tipo_sangre", "direccion", "parentesco",
              "representante", "contacto_emergencia"]
    encabezar(h, campos)
    columna_estado = campos.index("estado_cedula") + 1
    for r in clientes:
        h.append([r.get(c) for c in campos])
        # Las filas que no se pueden cargar se ven de lejos. Un aviso
        # que hay que ir a buscar a otra hoja no se lee.
        if r["estado_cedula"] == "CORREGIR":
            h.cell(row=h.max_row, column=columna_estado).fill = rojo

    h2 = libro.create_sheet("Representantes")
    encabezar(h2, ["nombre_completo", "nombre", "apellido", "correo",
                   "telefono", "menores_a_cargo", "quienes"])
    for r in representantes:
        h2.append([r["nombre_completo"], r["nombre"], r["apellido"],
                   r["correo"], r["telefono"], len(r["a_cargo"]),
                   ", ".join(r["a_cargo"])])
        if not r["nombre"]:
            for celda in h2[h2.max_row]:
                celda.fill = rojo

    h3 = libro.create_sheet("Revisar")
    encabezar(h3, ["fila", "quien", "gravedad", "detalle"])
    for r in sorted(revisar, key=lambda x: (x["gravedad"] != "decision",
                                            str(x["fila"]))):
        h3.append([r["fila"], r["quien"], r["gravedad"], r["detalle"]])
        if r["gravedad"] == "decision":
            for celda in h3[h3.max_row]:
                celda.fill = rojo
        elif r["gravedad"] == "revisar":
            for celda in h3[h3.max_row]:
                celda.fill = amarillo

    for hoja in libro.worksheets:
        for columna in hoja.columns:
            ancho = max(len(str(c.value or "")) for c in columna)
            hoja.column_dimensions[columna[0].column_letter].width = \
                min(max(ancho + 2, 10), 55)
    libro.save(salida)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    filas = leer(sys.argv[1])
    clientes, representantes, revisar = procesar(filas)
    escribir(clientes, representantes, revisar, sys.argv[2])

    decisiones = sum(1 for r in revisar if r["gravedad"] == "decision")
    print(f"{len(filas)} filas leidas")
    print(f"{len(clientes)} menores normalizados")
    print(f"{len(representantes)} representantes distintos")
    print(f"{len(revisar)} avisos, de los cuales {decisiones} "
          f"necesitan que una persona decida")
    print(f"\nescrito en {sys.argv[2]}")


if __name__ == "__main__":
    main()
