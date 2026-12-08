-- ================================================================
--  Teléfonos que no son ecuatorianos, y contactos con dos números
-- ================================================================
--
--  Por qué
--  -------
--  telefono y contacto_emergencia son varchar(10), que da justo para
--  un celular de Ecuador y nada más. En la carga de las bases
--  quedaron fuera trece números por no caber:
--
--    * cuatro extranjeros, de Colombia y Francia, que el gimnasio
--      usa para WhatsApp y quiere conservar;
--    * un representante que dejó dos números ("0982590901 o
--      0997638893") porque en uno no siempre contesta;
--    * el resto eran errores de tipeo y se quedan vacíos.
--
--  No se truncaron a diez a propósito: un teléfono cortado parece
--  válido y no lo es, y al que marca no le dice que está mal. Un
--  campo vacío sí se nota.
--
--  Por qué 30 y no 15
--  ------------------
--  Un número internacional con prefijo entra en 15. Treinta deja
--  lugar para dos números separados por una barra, que es el caso
--  que ya apareció. Es texto que solo se muestra: no hay enlaces de
--  WhatsApp ni validación que se rompan si trae algo raro.
--
--  Se puede correr dos veces.
--
--  Uso:  sudo -u postgres psql -d totem -P pager=off \
--             -f alter-telefonos-largos.sql
-- ================================================================

BEGIN;

ALTER TABLE clientes ALTER COLUMN telefono            TYPE varchar(30);
ALTER TABLE clientes ALTER COLUMN contacto_emergencia TYPE varchar(30);

-- Los que se quedaron fuera de la carga. Van por cédula, que es lo
-- único que no cambia, y solo si el campo sigue vacío: así correrlo
-- de nuevo no pisa una corrección hecha a mano después.
--
-- Las cédulas salen de la planilla, no de memoria. Las escribí de
-- memoria en el primer borrador y dos de tres estaban mal.

-- Geanina Chamba, número de Francia
UPDATE clientes SET telefono = '+33744915882'
 WHERE cedula = '0922400106' AND coalesce(telefono, '') = '';

-- Vanessa Carrión, Colombia
UPDATE clientes SET telefono = '+573105848700'
 WHERE cedula = '0958411928' AND coalesce(telefono, '') = '';

-- Andrés Gutiérrez, Colombia. En la planilla venían como
-- "057 3106478001": 57 es el código del país y los diez dígitos
-- siguientes el celular, así que se guardan en forma internacional,
-- que es la que sirve para WhatsApp.
UPDATE clientes SET telefono = '+573106478001'
 WHERE cedula = '1144026685' AND coalesce(telefono, '') = '';
UPDATE clientes SET contacto_emergencia = '+573016891188'
 WHERE cedula = '1144026685' AND coalesce(contacto_emergencia, '') = '';

-- Nixon Eraldo Cumbicos Jiménez, representante de Liam. Dejó dos
-- números porque en uno no siempre contesta; se guardan los dos.
-- Separados por barra y no por " o ": la barra no se confunde con
-- parte de un número y es más corta.
UPDATE clientes SET telefono = '0982590901 / 0997638893'
 WHERE cedula = '1103347975' AND coalesce(telefono, '') = '';

-- Víctor Rolando Quespas Valencia YA ESTÁ en la base, como cliente.
--
-- Lo di por pendiente y me equivoqué: la carga lo saltó como
-- deportista (39 años en categoría U15), pero lo creó igual desde su
-- propia fila de representante, porque en el formulario se puso a sí
-- mismo. Quedó con su nombre, cédula, correo y teléfono.
--
-- Lo único que le falta es la fecha de nacimiento: las filas de
-- representante no la traen, y la suya vive en la fila de
-- deportista, que fue la que se saltó. Eso sí se completa acá.
--
-- Sigue SIN representante, y así debe quedar: apuntarse a uno mismo
-- dejaría una ficha que se referencia a sí misma.
UPDATE clientes
   SET fecha_nacimiento = '1986-12-25'
 WHERE cedula = '1002914339' AND fecha_nacimiento IS NULL;

COMMIT;

-- Comprobación
SELECT column_name, character_maximum_length AS largo
  FROM information_schema.columns
 WHERE table_name = 'clientes'
   AND column_name IN ('telefono', 'contacto_emergencia')
 ORDER BY column_name;

SELECT count(*) AS telefonos_internacionales
  FROM clientes WHERE telefono LIKE '+%' OR contacto_emergencia LIKE '+%';
