-- Consumidor final: una ficha de sistema para la venta sin nombre.
--
-- facturas.id_cliente es NOT NULL y apunta a clientes. Esa regla es
-- buena y no se toca: sin ella aparecerían facturas sin dueño y
-- ningún reporte volvería a cuadrar. Pero el mostrador vende aguas y
-- barras a gente que no da su cédula, y hoy no hay forma de
-- registrarlo sin inventar un cliente.
--
-- La salida es una ficha única, marcada como de sistema, a la que se
-- cuelgan esas ventas. No es un cliente: no cumple años, no tiene
-- membresía, no aparece en el listado ni en los avisos, y al SRI va
-- como 9999999999999, que es la identificación que el organismo
-- reserva para el consumidor final.
--
-- Idempotente: se puede correr dos veces.

BEGIN;

-- 1. La marca.
--
-- Hace falta una columna y no basta con reconocer la ficha por el
-- nombre: alguien puede llamarse así, y un apellido no es una regla.
ALTER TABLE clientes
    ADD COLUMN IF NOT EXISTS es_sistema BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN clientes.es_sistema IS
    'Ficha interna, no una persona. Queda fuera de listados y avisos.';

-- 2. Que no haya dos.
--
-- Dos consumidores finales partirían las ventas anónimas en dos
-- montones sin que nadie se entere. El índice parcial lo impide a
-- nivel de base, no de aplicación.
CREATE UNIQUE INDEX IF NOT EXISTS ux_cliente_sistema
    ON clientes ((TRUE)) WHERE es_sistema;

-- 3. La ficha.
--
-- Sin cédula: la columna admite diez caracteres y la del SRI tiene
-- trece. El 9999999999999 se pone al exportar, que es donde importa;
-- guardarlo recortado sería guardar un dato falso.
INSERT INTO clientes (nombre, apellido, es_sistema)
SELECT 'Consumidor', 'Final', TRUE
 WHERE NOT EXISTS (SELECT 1 FROM clientes WHERE es_sistema);

COMMIT;

-- Comprobación.
SELECT CASE
         WHEN count(*) = 1 THEN 'OK consumidor final listo (id ' ||
                                max(id_cliente) || ')'
         ELSE 'REVISAR hay ' || count(*) || ' fichas de sistema'
       END AS resultado
  FROM clientes
 WHERE es_sistema;
