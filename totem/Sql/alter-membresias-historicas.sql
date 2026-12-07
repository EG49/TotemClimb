-- ================================================================
--  Vigencias históricas: lo que se cobró antes de que existiera
--  el sistema
-- ================================================================
--
--  El problema
--  -----------
--  membresias.id_factura es NOT NULL, y es a propósito: esa columna
--  es lo que garantiza que toda vigencia se pueda rastrear hasta un
--  pago. Pero hay gente que pagó la semana pasada, cuando el sistema
--  todavía no estaba, y su cobro vive en el otro lado (papel,
--  Contífico). Necesitan vigencia acá sin que su plata se cuente acá.
--
--  La decisión
--  -----------
--  Un respaldo marcado como carga histórica. La membresía apunta a
--  él, pero el registro queda fuera del listado de facturas, del SRI
--  y de Contífico. Es el libro de lo que existía antes.
--
--  Por qué el monto va en 0 y no marcado
--  -------------------------------------
--  Si el pago ya está facturado en el otro sistema, poner la cifra
--  acá significa que dos sistemas reclaman el mismo ingreso, y que
--  no se sume depende de que ninguna consulta se olvide de filtrar.
--  Son cinco o seis consultas, hoy, y las que se escriban mañana.
--
--  Con el total en 0 no hay nada que filtrar: ninguna suma de dinero
--  puede equivocarse porque no hay ningún número que sumar. El monto
--  real va en nota_historica, que es texto y nadie suma. Un total mal
--  sumado no se nota hasta que alguien decide algo con él.
--
--  Lo que SÍ hay que filtrar es la visibilidad: el listado de
--  facturas, la cola del SRI, la carga a Contífico y los conteos.
--
--  Uso:  sudo -u postgres psql -d totem -f alter-membresias-historicas.sql
-- ================================================================

BEGIN;

ALTER TABLE facturas
    ADD COLUMN IF NOT EXISTS es_carga_historica BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE facturas
    ADD COLUMN IF NOT EXISTS nota_historica TEXT;

-- Un respaldo histórico no mueve dinero, nunca. La regla vive en la
-- base y no solo en el código: si mañana alguien crea uno desde una
-- consola, la base lo rechaza igual.
ALTER TABLE facturas DROP CONSTRAINT IF EXISTS chk_factura_historica_sin_monto;
ALTER TABLE facturas ADD CONSTRAINT chk_factura_historica_sin_monto CHECK (
    NOT es_carga_historica
    OR (total = 0 AND subtotal = 0 AND iva = 0 AND saldo_pendiente = 0)
);

-- Y nunca va al SRI. Un comprobante histórico no se emite: ya se
-- emitió en otro lado, y emitirlo de nuevo sería facturar dos veces
-- el mismo cobro.
ALTER TABLE facturas DROP CONSTRAINT IF EXISTS chk_factura_historica_sin_sri;
ALTER TABLE facturas ADD CONSTRAINT chk_factura_historica_sin_sri CHECK (
    NOT es_carga_historica
    OR (sri_estado IS NULL AND sri_clave_acceso IS NULL
        AND sri_secuencial IS NULL)
);

-- La nota es el único lugar donde queda el monto real, así que sin
-- nota el registro no sirve para nada: no se sabe cuánto se cobró ni
-- dónde está la factura de verdad.
ALTER TABLE facturas DROP CONSTRAINT IF EXISTS chk_factura_historica_con_nota;
ALTER TABLE facturas ADD CONSTRAINT chk_factura_historica_con_nota CHECK (
    NOT es_carga_historica
    OR (nota_historica IS NOT NULL AND length(trim(nota_historica)) > 0)
);

-- Numeración aparte. La serie F- es la numeración real del gimnasio y
-- un registro histórico no tiene por qué consumirle un número: dejaría
-- huecos en una secuencia que se mira para cuadrar.
CREATE SEQUENCE IF NOT EXISTS seq_numero_historico START 1;

-- Y los permisos, que esta migracion olvido la primera vez.
--
-- Una secuencia nueva NO hereda los permisos del esquema: el bloque
-- de alta fija ALTER DEFAULT PRIVILEGES solo ON TABLES. Sin esto,
-- pg_dump falla al leer last_value y el respaldo de la noche se cae
-- entero, y nextval() da "permission denied" al registrar una
-- membresia pasada. Paso de verdad, tres noches seguidas.
--
-- El usuario se deduce igual que en arreglar-permisos-secuencias.sql,
-- que ademas arregla la regla para las secuencias futuras.
DO $$
DECLARE app text;
BEGIN
    SELECT grantee INTO app FROM information_schema.role_table_grants
     WHERE table_schema = 'public' AND table_name = 'clientes'
       AND privilege_type = 'INSERT'
       AND grantee <> (SELECT pg_get_userbyid(relowner) FROM pg_class
                        WHERE relname = 'clientes' AND relkind = 'r')
     LIMIT 1;
    IF app IS NOT NULL THEN
        EXECUTE format('GRANT USAGE, SELECT ON SEQUENCE seq_numero_historico '
                       'TO %I', app);
        RAISE NOTICE 'permisos de la secuencia dados a %', app;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_facturas_historicas
    ON facturas (es_carga_historica)
 WHERE es_carga_historica;

-- ---------- Bitácora ----------
-- La lista de acciones se deriva de la restricción viva, no se
-- escribe a mano. Una migración anterior la escribió a mano con 26
-- acciones cuando había 32, y habría roto CONTIFICO_CARGADO,
-- CORREO_ENVIADO y PASSWORD_CAMBIADA al correrla.
DO $$
DECLARE
    objetivo CONSTANT text := 'MEMBRESIA_HISTORICA_CREADA';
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

COMMIT;

-- Comprobación: tiene que decir t, t, t y 0.
SELECT EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_name = 'facturas'
                  AND column_name = 'es_carga_historica') AS columna_marca,
       EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_name = 'facturas'
                  AND column_name = 'nota_historica')     AS columna_nota,
       EXISTS (SELECT 1 FROM pg_constraint
                WHERE conname = 'chk_bitacora_accion'
                  AND pg_get_constraintdef(oid)
                      LIKE '%MEMBRESIA_HISTORICA_CREADA%') AS accion_bitacora,
       (SELECT count(*) FROM facturas WHERE es_carga_historica) AS historicas;
