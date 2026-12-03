-- ============================================================
-- Tres datos que la ficha del socio todavia no guarda
--
-- La planilla de juveniles 2026 trae tipo de sangre, direccion y
-- parentesco del representante. Los dos primeros son datos de la
-- persona; el tercero describe el vinculo con su representante, y
-- como cada menor tiene uno solo, vive en la fila del menor.
--
-- El tipo de sangre importa de verdad en un gimnasio de escalada: es
-- lo primero que pregunta una ambulancia. Por eso se guarda
-- normalizado y no como texto libre: en la planilla original el mismo
-- grupo llego escrito de once formas distintas ('O+', '0+', 'ORh +',
-- 'O positivo'...), y asi no sirve para buscarlo cuando hace falta.
--
-- Se acepta nulo a proposito. Varias familias contestaron 'No se', y
-- un dato desconocido tiene que poder quedar vacio: inventarlo seria
-- peor que no tenerlo, porque nadie dudaria de el.
--
-- Idempotente: se puede correr dos veces sin romper nada.
-- ============================================================

ALTER TABLE clientes
    ADD COLUMN IF NOT EXISTS tipo_sangre VARCHAR(3);

ALTER TABLE clientes
    ADD COLUMN IF NOT EXISTS direccion VARCHAR(200);

ALTER TABLE clientes
    ADD COLUMN IF NOT EXISTS parentesco_representante VARCHAR(20);

-- PostgreSQL no admite ADD CONSTRAINT IF NOT EXISTS, asi que se
-- pregunta antes. Sin esto, la segunda corrida aborta el archivo
-- entero y las migraciones que vengan detras no se ejecutan.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conname = 'chk_tipo_sangre') THEN
        ALTER TABLE clientes ADD CONSTRAINT chk_tipo_sangre
            CHECK (tipo_sangre IS NULL OR tipo_sangre IN
                   ('A+','A-','B+','B-','AB+','AB-','O+','O-'));
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conname = 'chk_parentesco') THEN
        ALTER TABLE clientes ADD CONSTRAINT chk_parentesco
            CHECK (parentesco_representante IS NULL OR
                   parentesco_representante IN
                   ('MADRE','PADRE','HERMANO','HERMANA','TIA','TIO',
                    'ABUELA','ABUELO','OTRO'));
    END IF;
END $$;

COMMENT ON COLUMN clientes.tipo_sangre IS
    'Grupo y factor. Nulo cuando la familia no lo sabe.';
COMMENT ON COLUMN clientes.direccion IS
    'Direccion domiciliaria, como la escribio la familia.';
COMMENT ON COLUMN clientes.parentesco_representante IS
    'Vinculo del representante con este socio. Nulo en los titulares.';
