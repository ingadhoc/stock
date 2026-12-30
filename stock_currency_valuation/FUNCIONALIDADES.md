# Stock Currency Valuation - Referencia funcional

## Alcance activo (cargado por manifest)

- Depende de `stock_account`, `stock_account_ux`, `stock_landed_costs`, `purchase_stock` y
  `product_replenishment_cost`.
- Modelos activos:
  - `product.category`: moneda secundaria por categoría.
  - `product.product` y `product.template`: costo en moneda secundaria y cálculos de valuación.
  - `stock.move`: valor del movimiento en moneda secundaria y su importe en los asientos.
  - `stock.picking`: cotización manual para ingresos de compra.
  - `product.value`: valor, valor previo y delta en moneda secundaria.
  - `stock.quant`: valor secundario por quant.
  - `stock.landed.cost` y `stock.valuation.adjustment.lines`: costos en destino en moneda secundaria.
  - `account.move`: diferencia de precio con importe en moneda.
  - `res.company`: cierre de la valuación con importe en moneda.
  - `account.accrued.orders.wizard`: provisiones del cierre con importe en moneda.
  - `stock.move.valuation`: asistente de valorización con importe en moneda.
  - `stock.avco.report` y `account.stock.valuation.report`: reportes.
- Vistas activas:
  - categoría de producto
  - picking
  - quants
  - producto/template
  - movimientos de stock
  - histórico de valores (`product.value`)
  - landed costs
  - asistente de valorización
  - reporte de costo promedio
- Demo activa:
  - categoría hija de Furniture con valuación en moneda secundaria
  - producto demo en esa categoría

## Funcionalidades implementadas

### 1) Moneda secundaria por categoría

- Campo `valuation_currency_id` (company_dependent) en categoría.
- Permite definir la moneda de valuación secundaria para todos los productos de la categoría.

Archivos:
- `models/product_category.py`
- `views/product_category.xml`

### 2) Costo y valuación del producto en moneda secundaria

- Campo relacionado `valuation_currency_id` en producto y template.
- Campo `standard_price_in_currency` con:
  - compute/inverse/search en template
  - almacenamiento company_dependent en variante
- Cálculo de:
  - `avg_cost_in_currency`
  - `total_value_in_currency`
- Soporte por método de costo: `standard`, `average`, `fifo`, sobre el motor de 20:
  `_run_standard_in_currency`, `_run_avco_in_currency` y `_run_fifo_in_currency` siguen a
  `_run_avco` / `_run_fifo` del core, con el modo `correction`.
- El recálculo hacia atrás de 20 (`_correct_inventory_valuation`) recalcula también el valor
  en moneda de los movimientos posteriores. Cada moneda se recalcula con sus propios valores:
  si se corrigen solo los pesos, el importe en moneda no cambia, y al revés. En FIFO se
  vuelven a consumir las capas en moneda (`_replay_fifo_in_currency`).
- Reutiliza contexto de valuación (fecha, company, warehouse).

Archivos:
- `models/product_product.py`
- `models/product_template.py`
- `views/product.xml`

### 3) Integración con reglas de reposición

- Agrega `average_in_currency` a `replenishment_cost_type`.
- Calcula costo de reposición desde `standard_price_in_currency`, convertido a moneda del producto y luego aplica regla de reposición si corresponde.

Archivo:
- `models/product_template.py`

### 4) Histórico de valores (`product.value`) en moneda secundaria

- Extiende `product.value` con:
  - `valuation_currency_id`
  - `value_in_currency`
  - `previous_value_in_currency` y `delta_in_currency`
- En `create`, completa por defecto:
  - `value` desde `standard_price`
  - `value_in_currency` desde `standard_price_in_currency` (si aplica)
- Un ajuste manual del valor en moneda de un movimiento tiene prioridad sobre el cálculo
  (`stock.move._get_manual_value_in_currency`), como `_get_manual_value` en el core.

Archivos:
- `models/product_value.py`
- `views/product_value_views.xml`

### 5) Movimientos de stock con valor secundario

- Extiende `stock.move` con:
  - `valuation_currency_id`
  - `value_in_currency`
  - `value_manual_in_currency` (compute + inverse)
- En `_set_value` calcula `value_in_currency`, en este orden:
  - ajuste manual (`product.value` del movimiento): manda sobre todo lo demás.
  - salida FIFO: las mismas capas que consume el core, a su propio valor en moneda.
    Una capa recibida antes de ponerle moneda a la categoría se convierte a la cotización
    de su recepción.
  - otra salida: `-qty × standard_price_in_currency` (costo vigente), negativo como `value`.
  - devolución de cliente, o componente que vuelve al desarmar una fabricación: el valor
    en moneda con que salió, proporcional a la cantidad. Lo devuelto al proveedor y vuelto
    a recibir se valúa como la compra, a la cotización de la recepción original salvo que
    el remito nuevo traiga una manual.
  - ajuste sin picking: `qty × standard_price_in_currency`.
  - compra en la moneda de valuación: el importe de la compra, de la factura o, sin
    factura, de la orden.
  - picking con cotización manual: `value × currency_rate`.
  - entrada que el core valúa al costo (por ejemplo, la vuelta desde una ubicación de
    consumo): `qty × standard_price_in_currency`.
  - el resto: el importe de la factura convertido a la fecha de la factura y, sin factura,
    el valor convertido a la fecha del movimiento.
- Los costos en destino validados se suman con su propio importe en moneda.
- Muestra `value_in_currency` en vistas de movimientos y valuación.

Archivos:
- `models/stock_move.py`
- `views/stock_move_views.xml`

### 6) Picking de compras con cotización manual

- En ingresos de compra:
  - calcula `valuation_currency_id` desde las categorías de los moves
  - permite capturar `inverse_currency_rate`
  - persiste `currency_rate`
- Compra en la moneda de valuación: la cotización manual no cambia el importe en moneda;
  da los pesos mientras no hay factura (`_get_value_from_quotation`). Con la factura
  publicada, mandan los pesos de la factura.
- Compra en otra moneda: el rate se usa para valuar el movimiento en moneda secundaria.

Archivos:
- `models/stock_picking.py`
- `models/stock_move.py`
- `views/stock_picking.xml`

### 7) Valor secundario en quants

- Campo `secondary_value` en `stock.quant` para usuarios de stock manager.
- Cálculo: `quantity * standard_price_in_currency`.
- Sólo para quants valuables (respeta exclusiones de valuación y ubicaciones no valuadas).
- Visible en listas de quants (normal y editable), con suma en editable.

Archivos:
- `models/stock_quant.py`
- `views/stock_quant_views.xml`

### 8) Datos demo

- Activa EUR (si estaba inactiva).
- Crea categoría demo bajo Furniture:
  - método `average`
  - valuación `real_time`
  - moneda secundaria `EUR`
- Crea producto demo asignado a esa categoría.

Archivo:
- `demo/stock_currency_valuation_demo.xml`

### 9) Landed costs en moneda secundaria

- Extiende `stock.landed.cost` con:
  - `valuation_currency_id`
  - `currency_rate` / `inverse_currency_rate` (cotización manual del costo)
- Extiende `stock.valuation.adjustment.lines` con:
  - `valuation_currency_id`: la del producto de la línea; un producto sin moneda no muestra
    importes en moneda.
  - `former_cost_in_currency`: el valor en moneda del movimiento, tomado al armar las líneas
    (`get_valuation_lines`), como el core toma `former_cost`: positivo también sobre una
    salida. No se recalcula después.
  - `additional_landed_cost_in_currency`: el costo adicional a la cotización del landed cost
    (la manual o la de su fecha).
  - `final_cost_in_currency`
- El valor en moneda secundaria del landed cost se descuenta del valor base del
  movimiento en `stock.move._set_value` para no contarlo dos veces.

Archivos:
- `models/stock_landed_cost.py`
- `views/stock_landed_cost_views.xml`

### 10) Asientos con importe en moneda

En cada asiento, la línea de la cuenta de valuación de stock lleva el importe en la moneda
de valuación. La contrapartida queda como la arma el core, en su moneda. Se escribe el
balance junto con el importe en moneda: solo, el importe en moneda recalcula el balance a
la cotización del día.

- Movimiento hacia o desde una ubicación con cuenta de valuación propia: el valor en moneda
  del movimiento, con el signo del balance (`stock.move._sync_entry_amount_currency`). Se
  sincroniza después de valuar, de crear el asiento y de cada recálculo hacia atrás, porque
  el core mueve ese asiento solo en balance.
- Costo en destino: el costo adicional en moneda de la línea de ajuste
  (`_create_account_move_line`).
- Diferencia de precio de un producto con costo estándar, con la factura en la moneda de
  valuación: la línea que saca la diferencia de la cuenta de stock la saca también en moneda,
  así la cuenta queda con el estándar en moneda (`account.move._get_price_difference_lines_vals`).
  Con costo promedio y FIFO no hay diferencia de precio en 20: el movimiento se valúa desde la
  factura. Una factura en otra moneda no lleva importe en la moneda de valuación en su línea:
  no hay nada que sacar.
- Costo de venta: en la factura de cliente, la línea de la cuenta de stock lleva el importe en
  moneda de la entrega (o, sin entrega, el del costo vigente) y la del gasto queda en moneda
  de compañía. Sigue a las correcciones posteriores del movimiento. En un período bloqueado la
  factura no se toca: la diferencia va en el asiento de corrección del core o, si no hay, en el
  próximo cierre (`account.move.line._sync_cogs_amount_currency`).
- Asistente de valorización: cada línea lleva su importe en moneda y el borrador muestra el
  total si todas comparten la moneda.

Archivos:
- `models/stock_move.py`
- `models/stock_landed_cost.py`
- `models/account_move.py`
- `models/account_move_line.py`
- `wizard/stock_move_valuation.py`

### 11) Cierre de la valuación y provisiones

- El cierre arma la variación en moneda como valor de inventario en moneda menos lo
  contabilizado con `amount_currency` en esa moneda, por cuenta (`_annotate_valuation_vals`).
- Con el cierre completo, `stock_account_ux` parte la línea de valuación por producto, y cada
  producto valuado en la moneda lleva su propia diferencia en moneda
  (`_get_pending_valuation_deltas_in_currency`). Los productos sin moneda de la misma cuenta
  quedan en moneda de compañía. Un cierre filtrado por tipo de movimiento prorratea.
- Lo que ninguna línea pudo llevar se completa con líneas solo en moneda, con balance cero,
  contra la misma contrapartida (`_get_valuation_vals_in_currency_only`). Pasa cuando los pesos
  ya coinciden (una compra facturada en pesos) o cuando pesos y moneda van en sentido contrario.
- Provisiones del cierre (nuevo en 20, una por orden a medio camino entre el stock y la
  factura, revertida al día siguiente): la línea de stock lleva el importe en moneda y la
  reversión lo devuelve (`account.accrued.orders.wizard._get_accrual_pending_cogs_vals`).
  - compra en la moneda de valuación: el importe del core, sin tocar.
  - compra en otra moneda: los pesos convertidos a la fecha de la provisión.
  - venta (entregada sin facturar, o al revés): cantidad × `standard_price_in_currency`,
    como se valúa una entrega.
  - producto sin moneda: como lo arma el core.
  - cuenta compartida por productos con distintas monedas de valuación: moneda de compañía,
    igual que su cierre.

Archivos:
- `models/res_company.py`
- `wizard/accrued_orders.py`

## Limitaciones y caveats

Cosas que el módulo **no** hace, o hace de una forma que conviene saber antes de
reportarlas como error.

### La valuación en moneda secundaria de la contabilidad aplica sólo hacia adelante

El balance inicial y la variación en moneda secundaria salen del `amount_currency` de
los apuntes de valuación. Los asientos posteados **antes** de esta versión no lo tienen,
y no se puede reconstruir: exigiría revaluar asientos ya contabilizados a una cotización
que nadie registró. Así que el histórico queda sin importe en moneda secundaria, y se
muestra así en vez de estimarlo. El primer cierre completo sí lleva el saldo en moneda de la
cuenta al valor del inventario: registra en ese momento todo lo que faltaba.

### El reporte de valuación todavía no muestra la moneda secundaria

Los datos ya se guardan —los asientos llevan `amount_currency`, y `product.value` guarda el
valor previo y el delta en moneda—, pero el reporte de valuación de inventario
(`account.stock.valuation.report`) sigue mostrando sólo la moneda de compañía. El módulo
solo extiende su criterio de revalorización: un ajuste que movió solo el valor en moneda
también cuenta.

### Los productos valuados por lote no se valúan en la moneda secundaria

Las salidas de un producto con valuación por lote o número de serie quedan en 0 en moneda,
aunque su categoría la tenga. Lo que se fabrica con ese producto entra sin ese valor.

### Una cuenta de valuación con dos monedas secundarias queda en moneda de compañía

Un apunte contable lleva **una** moneda. Si una misma cuenta de valuación junta productos
valuados en monedas secundarias distintas, no hay forma de expresar las dos en la línea
del cierre, así que el cierre de esa cuenta queda en moneda de compañía en lugar de elegir
una (`_get_valuation_currency_by_account`). Mismo criterio en el borrador del asistente: el
total en moneda aparece sólo si todas las líneas coinciden.

Los productos **sin** moneda secundaria no descalifican la cuenta: el cierre se parte por
producto y cada uno lleva lo suyo. Igual se recomienda que una categoría valuada en moneda
tenga su propia cuenta de valuación: así el saldo en moneda de la cuenta se lee directo
contra el inventario en moneda.

### Una contrapartida que va en sentido contrario queda en moneda de compañía

El core exige que balance e importe en moneda vayan del mismo lado
(`_check_amount_currency_balance_sign`). Si pesos y dólares se mueven en sentido contrario
—por las cotizaciones, o por productos sin moneda en la misma cuenta—, esa línea queda en
moneda de compañía en vez de hacer fallar el asiento. En el cierre completo, el importe en
moneda va en líneas aparte con balance cero; en la diferencia de precio lo completa el
próximo cierre.

### Las reclasificaciones de ubicación no se netean del lado en moneda

El `extra_balance` que el cierre netea por reclasificaciones de ubicación es hoy un
concepto sólo en moneda de compañía. La variación en moneda secundaria se calcula como
valor de inventario menos lo contabilizado, sin ese neteo.

### Cambiar la moneda de valuación de una categoría no es un flujo soportado

Se define una vez al implementar la categoría. Los `product.value` históricos **no** se
recalculan si cambia: cada uno queda pineado a la moneda vigente cuando se registró.
