-- ============================================================
-- ALTER: productos.activo
-- ============================================================
-- Un producto que deja de venderse no se puede borrar, porque
-- detalle_factura lo referencia y las facturas antiguas deben
-- seguir mostrando qué se vendió. Se desactiva: desaparece de la
-- lista al cobrar, pero el historial queda intacto.
-- planes_membresia ya tenía esta columna; productos no.

-- IF NOT EXISTS como el resto de los alter: el esquema v4 ya trae
-- esta columna, asi que sobre una base nueva esto sobra. Sin la
-- guarda, correrlo ahi cortaba la instalacion entera.
ALTER TABLE productos
    ADD COLUMN IF NOT EXISTS activo BOOLEAN NOT NULL DEFAULT TRUE;
