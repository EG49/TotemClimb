-- ================================================================
--  Pases de un dia vendidos con la regla vieja
-- ================================================================
--
--  Que arregla
--  -----------
--  Un pase del dia vale el dia que se compra y nada mas. Hasta la
--  correccion, el fin se ponia en inicio + 1 dia, y el ingreso se
--  decide con fecha_fin >= CURRENT_DATE: quien pagaba el jueves a las
--  cinco de la tarde podia volver el viernes a las diez de la mañana
--  sin pagar.
--
--  El codigo ya esta corregido, asi que las ventas nuevas salen bien.
--  Este archivo corrige las que quedaron de antes.
--
--  Alcance
--  -------
--  Solo planes que duran UN dia (unidad DIA, duracion 1): el pase del
--  dia y las promos atadas a un dia de la semana. Un paquete de 5
--  pases dura 30 dias a proposito y no se toca.
--
--  Sale de la duracion del plan, no de una lista de nombres: una
--  promo nueva queda cubierta sin venir a editar este archivo.
--
--  Se puede correr dos veces
--  -------------------------
--  La condicion es fecha_fin > fecha_inicio. Despues de la primera
--  corrida ya no hay filas que cumplan, asi que la segunda no hace
--  nada. No hace falta marca en configuracion.
--
--  Uso:  sudo -u postgres psql -d totem -f corregir-pases-de-un-dia.sql
-- ================================================================

BEGIN;

-- Antes: que se va a tocar.
SELECT m.id_membresia,
       c.nombre || ' ' || c.apellido AS cliente,
       p.nombre AS plan,
       m.fecha_inicio,
       m.fecha_fin AS fin_actual,
       m.fecha_inicio AS fin_corregido,
       (m.fecha_fin >= CURRENT_DATE) AS entraria_hoy_sin_pagar
  FROM membresias m
  JOIN clientes c ON c.id_cliente = m.id_cliente
  JOIN planes_membresia p ON p.id_plan = m.id_plan
 WHERE p.unidad_duracion = 'DIA'
   AND p.duracion = 1
   AND m.fecha_fin > m.fecha_inicio
 ORDER BY m.id_membresia;

-- Los clientes tocados, para refrescarles el cache despues.
CREATE TEMP TABLE _tocados ON COMMIT DROP AS
SELECT DISTINCT m.id_cliente
  FROM membresias m
  JOIN planes_membresia p ON p.id_plan = m.id_plan
 WHERE p.unidad_duracion = 'DIA'
   AND p.duracion = 1
   AND m.fecha_fin > m.fecha_inicio;

UPDATE membresias m
   SET fecha_fin = m.fecha_inicio
  FROM planes_membresia p
 WHERE p.id_plan = m.id_plan
   AND p.unidad_duracion = 'DIA'
   AND p.duracion = 1
   AND m.fecha_fin > m.fecha_inicio;

-- clientes.vigente_hasta es un cache de MAX(fecha_fin) de las
-- membresias ACTIVAS. Si no se refresca, la ficha sigue diciendo que
-- la persona esta vigente aunque la membresia ya no lo diga, y el
-- panel la sigue mostrando. Se recalcula igual que lo hace la
-- aplicacion en actualizar_cache_cliente().
UPDATE clientes c
   SET vigente_hasta = (
         SELECT MAX(fecha_fin) FROM membresias
          WHERE id_cliente = c.id_cliente AND estado = 'ACTIVA'
       )
 WHERE c.id_cliente IN (SELECT id_cliente FROM _tocados);

-- Despues: tiene que devolver cero filas.
SELECT count(*) AS pases_de_un_dia_que_pasan_del_dia
  FROM membresias m
  JOIN planes_membresia p ON p.id_plan = m.id_plan
 WHERE p.unidad_duracion = 'DIA'
   AND p.duracion = 1
   AND m.fecha_fin > m.fecha_inicio;

COMMIT;
