-- ================================================================
--  Permisos de las secuencias que se crean después del esquema
-- ================================================================
--
--  Qué pasó
--  --------
--  El respaldo de la noche falló con:
--
--      pg_dump: error: query failed: ERROR: permission denied
--      for sequence seq_numero_historico
--
--  La migración alter-membresias-historicas.sql creó esa secuencia
--  y nadie le dio permisos al usuario de la aplicación. No es un
--  olvido aislado: el bloque de permisos del esquema dice
--
--      GRANT USAGE, SELECT ON ALL SEQUENCES ...        <- una vez
--      ALTER DEFAULT PRIVILEGES ... ON TABLES ...      <- a futuro
--
--  Cubre las TABLAS futuras y no las SECUENCIAS futuras. Así que
--  toda secuencia creada después del alta queda sin permisos, y lo
--  mismo le pasará a la próxima si no se arregla la regla.
--
--  Qué rompía
--  ----------
--  Las dos cosas, no una:
--
--    * pg_dump lee last_value de cada secuencia, así que el
--      respaldo entero falla. Lleva fallando desde que corrió la
--      migración, cada noche.
--    * nextval() también necesita USAGE, así que registrar una
--      membresía pasada da "permission denied" en la pantalla.
--
--  Qué hace este archivo
--  ---------------------
--  1. Le da permisos a TODAS las secuencias, no solo a la que falló:
--     si una se escapó, pueden haberse escapado otras.
--  2. Agrega la regla por omisión para las secuencias futuras, que
--     es lo que faltaba. Sin esto, la próxima migración que cree
--     una secuencia vuelve a tumbar el respaldo.
--
--  El usuario de la aplicación se deduce, no se escribe a mano: es
--  el que puede INSERT en clientes sin ser el dueño. Un nombre
--  escrito a mano se equivoca justo en el servidor donde el usuario
--  se llama distinto.
--
--  Se puede correr dos veces.
--
--  Uso:  sudo -u postgres psql -d totem -P pager=off \
--             -f arreglar-permisos-secuencias.sql
-- ================================================================

BEGIN;

DO $$
DECLARE
    app  text;
    n    int;
BEGIN
    SELECT grantee INTO app
      FROM information_schema.role_table_grants
     WHERE table_schema = 'public'
       AND table_name = 'clientes'
       AND privilege_type = 'INSERT'
       AND grantee <> (SELECT pg_get_userbyid(relowner) FROM pg_class
                        WHERE relname = 'clientes' AND relkind = 'r')
       AND grantee NOT IN ('PUBLIC')
     LIMIT 1;

    IF app IS NULL THEN
        RAISE EXCEPTION
            'No se pudo deducir el usuario de la aplicación. Revise '
            'quién tiene INSERT sobre clientes y haga el GRANT a mano; '
            'no se toca nada.';
    END IF;

    RAISE NOTICE 'usuario de la aplicación: %', app;

    EXECUTE format(
        'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I', app);

    -- Lo que faltaba: la regla para las secuencias que se creen
    -- después. Se fija para el dueño de las tablas, que es quien
    -- corre las migraciones.
    EXECUTE format(
        'ALTER DEFAULT PRIVILEGES IN SCHEMA public '
        'GRANT USAGE, SELECT ON SEQUENCES TO %I', app);

    -- Se cuenta sobre pg_sequences y no sobre pg_class: con
    -- pg_class el planificador puede evaluar has_sequence_privilege
    -- ANTES del filtro relkind='S' y revienta con "pg_toast_... is
    -- not a sequence". La vista ya trae solo secuencias.
    SELECT count(*) INTO n FROM pg_sequences
     WHERE schemaname = 'public'
       AND NOT has_sequence_privilege(
                 app, format('%I.%I', schemaname, sequencename), 'USAGE');
    IF n > 0 THEN
        RAISE EXCEPTION 'Quedaron % secuencias sin permiso para %', n, app;
    END IF;
    RAISE NOTICE 'todas las secuencias quedaron accesibles para %', app;
END $$;

COMMIT;

-- Comprobación: la columna "puede" tiene que decir t en todas.
SELECT sequencename AS secuencia,
       has_sequence_privilege(
           (SELECT grantee FROM information_schema.role_table_grants
             WHERE table_schema = 'public' AND table_name = 'clientes'
               AND privilege_type = 'INSERT'
               AND grantee <> (SELECT pg_get_userbyid(relowner)
                                 FROM pg_class WHERE relname = 'clientes'
                                  AND relkind = 'r')
             LIMIT 1),
           format('%I.%I', schemaname, sequencename), 'USAGE') AS puede
  FROM pg_sequences
 WHERE schemaname = 'public'
 ORDER BY 2, 1;
