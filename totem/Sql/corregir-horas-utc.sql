-- ============================================================
-- Corregir las horas que se guardaron en UTC
--
-- EL PROBLEMA
--
-- Doce columnas de la base traen DEFAULT CURRENT_TIMESTAMP, o sea que
-- la hora no la pone Python sino PostgreSQL. Y PostgreSQL no usa la
-- zona horaria del sistema operativo: trae la suya, que el paquete de
-- Debian y Ubuntu deja en Etc/UTC.
--
-- Por eso "timedatectl set-timezone America/Guayaquil" arregla el
-- reloj de Python y deja la base cinco horas adelantada. Las dos cosas
-- parecen una sola y son dos ajustes distintos.
--
-- Consecuencia: toda factura, todo abono de fiado y todo registro de
-- bitacora escrito en el servidor quedo con cinco horas de mas. Una
-- venta de las 19:30 del lunes figura como las 00:30 del martes, y
-- entra en la contabilidad del dia equivocado.
--
-- ANTES DE CORRER ESTE ARCHIVO
--
-- 1. Arregle la zona, o el problema sigue llegando mientras corrige:
--
--      sudo -u postgres psql -c "ALTER SYSTEM SET timezone = 'America/Guayaquil';"
--      sudo -u postgres psql -c "ALTER SYSTEM SET log_timezone = 'America/Guayaquil';"
--      sudo -u postgres psql -c "SELECT pg_reload_conf();"
--      sudo systemctl restart totem
--
--    El reinicio del servicio no es opcional: el pool reusa conexiones
--    abiertas, y esas conservan la zona vieja hasta que se cierran.
--
-- 2. Saque un respaldo. ESTO NO SE DESHACE:
--
--      pg_dump -U postgres -d totem -Fc -f antes-de-corregir-horas.dump
--
-- COMO SE CORRE
--
--   psql -U postgres -d totem -v ON_ERROR_STOP=1 \
--        -v desde="'2026-11-25'" -f Sql/corregir-horas-utc.sql
--
-- "desde" es la fecha en que el sistema empezo a grabar en el
-- servidor. Las filas anteriores a esa fecha vienen de la PC del
-- gimnasio, donde PostgreSQL si estaba en hora de Ecuador: esas ya
-- estan bien y moverlas las dañaria. Si nunca hubo datos de la PC,
-- ponga una fecha muy anterior, por ejemplo '2000-01-01'.
--
-- Ecuador no tiene horario de verano, asi que el desfase es de cinco
-- horas exactas en cualquier fecha del año. Aun asi la correccion se
-- hace con AT TIME ZONE y no restando cinco horas a mano, porque
-- AT TIME ZONE es la operacion correcta y no depende de que eso siga
-- siendo cierto.
-- ============================================================

\set ON_ERROR_STOP on
\timing off

-- ---------- Guarda: la zona tiene que estar arreglada ----------
SELECT current_setting('TIMEZONE') NOT IN
       ('America/Guayaquil', 'America/Bogota', 'America/Lima') AS sigue_mal \gset

\if :sigue_mal
\echo ''
\echo 'ABORTADO: la base sigue en una zona que no es la de Ecuador.'
\echo 'Corrija la zona primero (vea las instrucciones al inicio de este'
\echo 'archivo). Si corrige las filas ahora, las que se graben despues'
\echo 'volveran a salir mal y no habra forma de distinguir unas de otras.'
\q
\endif

-- ---------- Guarda: que no se corra dos veces ----------
-- Esta correccion NO es idempotente: correrla dos veces resta diez
-- horas en lugar de cinco, y el resultado no se distingue a simple
-- vista de un dato bueno. Por eso al terminar deja una marca en la
-- tabla de configuracion, y si la marca ya esta, no se vuelve a
-- correr. Sin esta guarda, la forma mas facil de dañar la base seria
-- dudar y correr el archivo otra vez por si acaso.
SELECT EXISTS (SELECT 1 FROM configuracion
                WHERE clave = 'horas_corregidas_utc') AS ya_se_corrigio \gset

\if :ya_se_corrigio
\echo ''
\echo 'ABORTADO: esta correccion ya se aplico en esta base.'
\echo 'Correrla de nuevo restaria otras cinco horas. La marca dice cuando:'
SELECT valor AS "se corrigio el" FROM configuracion
 WHERE clave = 'horas_corregidas_utc';
\echo ''
\echo 'Si de verdad necesita volver a correrla (por ejemplo porque'
\echo 'restauro un respaldo viejo encima), borre la marca a proposito:'
\echo '  DELETE FROM configuracion WHERE clave = ''horas_corregidas_utc'';'
\q
\endif

\echo ''
\echo '=== Lo que se va a cambiar ==='
\echo ''

-- ---------- Vista previa ----------
-- Mirar antes de tocar: si estos numeros no cuadran con lo que usted
-- sabe del gimnasio, pare aqui.
SELECT 'facturas' AS tabla, count(*) AS filas,
       min(fecha)::date AS desde, max(fecha)::date AS hasta
  FROM facturas WHERE fecha >= :desde::timestamp
UNION ALL
SELECT 'pagos_fiado', count(*), min(fecha)::date, max(fecha)::date
  FROM pagos_fiado WHERE fecha >= :desde::timestamp
UNION ALL
SELECT 'bitacora', count(*), min(fecha)::date, max(fecha)::date
  FROM bitacora WHERE fecha >= :desde::timestamp
UNION ALL
SELECT 'clientes', count(*), min(fecha_registro)::date, max(fecha_registro)::date
  FROM clientes WHERE fecha_registro >= :desde::timestamp
UNION ALL
SELECT 'empleados', count(*), min(fecha_registro)::date, max(fecha_registro)::date
  FROM empleados WHERE fecha_registro >= :desde::timestamp
UNION ALL
SELECT 'posibles_clientes', count(*), min(fecha_registro)::date, max(fecha_registro)::date
  FROM posibles_clientes WHERE fecha_registro >= :desde::timestamp
UNION ALL
SELECT 'gastos', count(*), min(fecha_registro)::date, max(fecha_registro)::date
  FROM gastos WHERE fecha_registro >= :desde::timestamp
UNION ALL
SELECT 'evento_inscritos', count(*), min(fecha_inscripcion)::date,
       max(fecha_inscripcion)::date
  FROM evento_inscritos WHERE fecha_inscripcion >= :desde::timestamp
UNION ALL
SELECT 'envios_correo', count(*), min(enviado_en)::date, max(enviado_en)::date
  FROM envios_correo WHERE enviado_en >= :desde::timestamp
UNION ALL
SELECT 'configuracion', count(*), min(fecha_actualizacion)::date,
       max(fecha_actualizacion)::date
  FROM configuracion WHERE fecha_actualizacion >= :desde::timestamp
ORDER BY 1;

\echo ''
\echo 'Cada una de esas filas va a retroceder cinco horas.'
\echo ''
\echo 'Ejemplo concreto, tomado de sus propias facturas:'

SELECT numero_factura,
       fecha AS "como figura ahora",
       (fecha AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
         AS "como va a quedar"
  FROM facturas
 WHERE fecha >= :desde::timestamp
 ORDER BY fecha DESC
 LIMIT 5;

\echo ''
\prompt 'Escriba CORREGIR y Enter para aplicar (o Ctrl-C para salir): ' respuesta
\echo ''

SELECT upper(:'respuesta') = 'CORREGIR' AS seguir \gset

\if :seguir

BEGIN;

UPDATE facturas SET fecha =
  (fecha AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha >= :desde::timestamp;

UPDATE pagos_fiado SET fecha =
  (fecha AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha >= :desde::timestamp;

UPDATE bitacora SET fecha =
  (fecha AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha >= :desde::timestamp;

UPDATE clientes SET fecha_registro =
  (fecha_registro AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha_registro >= :desde::timestamp;

UPDATE empleados SET fecha_registro =
  (fecha_registro AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha_registro >= :desde::timestamp;

UPDATE posibles_clientes SET fecha_registro =
  (fecha_registro AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha_registro >= :desde::timestamp;

UPDATE gastos SET fecha_registro =
  (fecha_registro AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha_registro >= :desde::timestamp;

UPDATE evento_inscritos SET fecha_inscripcion =
  (fecha_inscripcion AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha_inscripcion >= :desde::timestamp;

UPDATE envios_correo SET enviado_en =
  (enviado_en AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE enviado_en >= :desde::timestamp;

UPDATE configuracion SET fecha_actualizacion =
  (fecha_actualizacion AT TIME ZONE 'UTC') AT TIME ZONE 'America/Guayaquil'
 WHERE fecha_actualizacion >= :desde::timestamp;

-- La marca va despues de los UPDATE y dentro de la misma transaccion:
-- asi su propia fecha no entra en la correccion, y si algo falla a
-- medio camino no queda una marca mintiendo que ya se corrigio.
INSERT INTO configuracion (clave, valor, descripcion)
VALUES ('horas_corregidas_utc',
        to_char(CURRENT_TIMESTAMP, 'YYYY-MM-DD HH24:MI:SS'),
        'Fecha en que se corrigieron las horas que PostgreSQL habia '
        'guardado en UTC. No borrar: evita que la correccion se '
        'aplique dos veces.');

COMMIT;

\echo ''
\echo 'Listo. Revise que la ultima factura cuadre con la hora real:'

SELECT numero_factura, fecha
  FROM facturas ORDER BY fecha DESC LIMIT 5;

\echo ''
\echo 'Y que la hora de la base sea la suya:'
SELECT current_setting('TIMEZONE') AS zona, CURRENT_TIMESTAMP AS ahora;

\else
\echo 'Cancelado. No se cambio nada.'
\endif
