-- ============================================================
-- Permitir que la bitácora registre cambios de membresía
--
-- El administrador va a poder corregir a mano la fecha desde la que
-- una membresía tiene vigencia. Hace falta cuando alguien llega con un
-- plan de tres meses comprado hace dos: la venta se registra hoy, pero
-- la vigencia no empezó hoy.
--
-- Es un cambio que mueve el acceso de una persona sin que medie una
-- venta, así que tiene que quedar anotado. La bitácora no aceptaba ni
-- la entidad MEMBRESIA ni una acción para esto, y sus restricciones
-- habrían rechazado el registro.
--
-- POR QUÉ ESTO NO REESCRIBE LA LISTA
--
-- La primera versión de este archivo volvía a escribir a mano las dos
-- listas completas. Tenía 26 acciones; las reales son 32. Faltaban
-- diez que el sistema usa todos los días (BLOQUE_FACTURADO,
-- CONTIFICO_CARGADO, CORREO_ENVIADO, PASSWORD_CAMBIADA...) y sobraban
-- otras inventadas.
--
-- Correr eso habría dejado el sistema rechazando acciones que hoy
-- funcionan, y nadie se habría enterado hasta que alguien cargara en
-- Contífico o cambiara una contraseña. Una lista escrita a mano se
-- queda vieja; esta se saca de la restricción que está puesta, así que
-- no puede perder un valor que yo no conozca.
--
-- Idempotente: si el valor ya está, no hace nada.
-- ============================================================

\set ON_ERROR_STOP on

DO $$
DECLARE
    objetivo CONSTANT text := 'MEMBRESIA';
    actuales text;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE conname = 'chk_bitacora_entidad'
                  AND pg_get_constraintdef(oid) LIKE '%' || objetivo || '%')
    THEN
        RAISE NOTICE 'la entidad % ya estaba permitida', objetivo;
    ELSE
        SELECT string_agg(quote_literal(v), ', ' ORDER BY v) INTO actuales
          FROM (SELECT DISTINCT unnest(regexp_matches(
                         pg_get_constraintdef(oid), '''([A-Z_]+)''', 'g')) AS v
                  FROM pg_constraint
                 WHERE conname = 'chk_bitacora_entidad') AS s;

        IF actuales IS NULL THEN
            RAISE EXCEPTION 'no se pudo leer la lista actual de entidades; '
                            'no se toca nada';
        END IF;

        EXECUTE 'ALTER TABLE bitacora DROP CONSTRAINT chk_bitacora_entidad';
        EXECUTE format(
            'ALTER TABLE bitacora ADD CONSTRAINT chk_bitacora_entidad '
            'CHECK (entidad IN (%s, %L))', actuales, objetivo);
        RAISE NOTICE 'entidad % agregada', objetivo;
    END IF;
END $$;

DO $$
DECLARE
    objetivo CONSTANT text := 'MEMBRESIA_FECHA_CAMBIADA';
    actuales text;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE conname = 'chk_bitacora_accion'
                  AND pg_get_constraintdef(oid) LIKE '%' || objetivo || '%')
    THEN
        RAISE NOTICE 'la acción % ya estaba permitida', objetivo;
    ELSE
        SELECT string_agg(quote_literal(v), ', ' ORDER BY v) INTO actuales
          FROM (SELECT DISTINCT unnest(regexp_matches(
                         pg_get_constraintdef(oid), '''([A-Z_]+)''', 'g')) AS v
                  FROM pg_constraint
                 WHERE conname = 'chk_bitacora_accion') AS s;

        IF actuales IS NULL THEN
            RAISE EXCEPTION 'no se pudo leer la lista actual de acciones; '
                            'no se toca nada';
        END IF;

        EXECUTE 'ALTER TABLE bitacora DROP CONSTRAINT chk_bitacora_accion';
        EXECUTE format(
            'ALTER TABLE bitacora ADD CONSTRAINT chk_bitacora_accion '
            'CHECK (accion IN (%s, %L))', actuales, objetivo);
        RAISE NOTICE 'acción % agregada', objetivo;
    END IF;
END $$;
