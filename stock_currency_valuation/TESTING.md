# stock_currency_valuation — Especificación de tests

Walkthrough numérico combinado para validar el comportamiento de `standard_price_in_currency` y `value_in_currency` ante las operaciones más representativas del módulo, y el mapa de la suite de tests. Los números son los que afirma `tests/test_combined_walkthrough.py`.

## Convenciones del documento

- Compañía con moneda **ARS**, moneda secundaria de la categoría = **USD**.
- Categoría de producto: `cost_method = average`, `valuation = real_time`, `valuation_currency_id = USD`, con su propia cuenta de valuación.
- Producto P en esa categoría. Estado inicial:
  - `standard_price = 0 ARS`
  - `standard_price_in_currency = 0 USD`
  - stock total = 0
- En `picking.currency_rate` y `stock.landed.cost.currency_rate` se persiste **USD por 1 ARS** (es lo que el código multiplica: `base_value × currency_rate`).
- Tasas usadas en el walkthrough:
  - Día 1: `1 USD = 1000 ARS` → `currency_rate = 0.001`
  - Día 2: `1 USD = 1200 ARS` → `currency_rate ≈ 0.000833`
  - Día 3: `1 USD = 1500 ARS` → `currency_rate ≈ 0.000667`
- En 20 una conversión a una fecha toma la última tasa **anterior** a esa fecha, así que `common.py` carga cada tasa un día antes.
- En 20 el valor de una salida es **negativo**, en las dos monedas.

## Operaciones cubiertas

1. Recepción de compra con cotización manual del picking.
2. Registro de costo en destino (landed cost) sobre una recepción ya valuada.
3. Recepción de compra a otra cotización.
4. Entrega a cliente.
5. Devolución del cliente.
6. Ajuste de inventario positivo (quant adjustment, sin `picking_id`).
7. Ajuste de inventario negativo.

## Tabla resumen del walkthrough

| Op | Día | Tipo | Qty mov. | `move.value` (ARS) | `move.value_in_currency` (USD) | Qty total | `total_value_in_currency` (USD) | `standard_price` (ARS) | **`standard_price_in_currency` (USD)** |
|----|-----|------|----------|--------------------|---------------------------------|-----------|---------------------------------|------------------------|-----------------------------------------|
| 0  | —   | Estado inicial            | —   | —      | —     | 0  | 0     | 0    | **0.00** |
| 1  | 1   | Recepción compra 1        | +10 | 10 000 | 10.00 | 10 | 10.00 | 1000 | **1.00** |
| 2  | 2   | Landed cost sobre Op 1    | —   | (+200 LC) | (+0.17)| 10 | 10.17 | 1020 | **1.02** |
| 3  | 2   | Recepción compra 2        | +10 | 24 000 | 20.00 | 20 | 30.17 | 1710 | **1.51** |
| 4  | 2   | Entrega a cliente         | -5  | -8 550 | -7.54 (qty × AVCO USD) | 15 | 22.63 | 1710 | **1.51** |
| 5  | 3   | Devolución del cliente    | +2  |  3 420 |  3.02 (espejo de la entrega) | 17 | 25.65 | 1710 | **1.51** |
| 6  | 3   | Ajuste de inventario +3   | +3  |  5 130 |  4.53 (qty × AVCO USD) | 20 | 30.18 | 1710 | **1.51** |
| 7  | 3   | Ajuste de inventario -2   | -2  | -3 420 | -3.02 (qty × AVCO USD) | 18 | 27.16 | 1710 | **1.51** |

## Detalle por operación

### Op 1 — Recepción de compra 1 (Día 1)

- `purchase.order` en ARS con 10 unid de P a 1000 ARS/unid; en el picking, `inverse_currency_rate = 1000` (el inverse setea `currency_rate = 0.001`); validar en Día 1.
- `move.value = 10 000 ARS`; `move.value_in_currency = 10 000 × 0.001 = 10.00 USD`.
- Producto: `qty_available = 10`, `total_value_in_currency = 10.00`, `avg_cost_in_currency = 1.00`, `standard_price = 1000`, `standard_price_in_currency = 1.00`.

### Op 2 — Landed cost sobre Op 1 (Día 2)

- `stock.landed.cost` sobre Op 1, fecha Día 2, una línea de 200 ARS, `inverse_currency_rate = 1200`.
- Línea de ajuste: `additional_landed_cost = 200`, `_get_currency_rate() ≈ 0.000833`, `additional_landed_cost_in_currency ≈ 0.17`. `former_cost_in_currency` es el valor en moneda del movimiento al armar las líneas (10.00), no `former_cost` convertido a la tasa del LC.
- Movimiento de Op 1: `value = 10 200`; `value_in_currency = 10.00 (base a la tasa del picking, Día 1) + 0.17 (LC a la tasa del LC, Día 2) = 10.17`.
- Producto: `total_value_in_currency = 10.17`, `standard_price = 1020`, `standard_price_in_currency = 1.02`.

**Disparidad esperada base vs. LC**: la base del move se valúa con la tasa del picking y el LC con la tasa del LC. Es intencional: el costo original ya quedó a su tasa histórica y el LC entra a la de su fecha. El test aserta las dos tasas para detectar si alguien las iguala.

**Sin cotización manual**, `_get_currency_rate()` usa la tasa de `cost_id.date`, y `_compute_amounts_in_currency` depende de esa fecha: cambiarla en borrador recalcula los importes en moneda (`test_amounts_in_currency_recompute_when_date_changes`).

### Op 3 — Recepción de compra 2 (Día 2)

- 10 unid a 2400 ARS/unid, `inverse_currency_rate = 1200`, validar en Día 2.
- `move.value = 24 000`; `move.value_in_currency ≈ 20.00`.
- Producto: `total_value_in_currency = 30.17`, `standard_price = (10 200 + 24 000) / 20 = 1710`, `standard_price_in_currency ≈ 1.5085 → 1.51`.

### Op 4 — Entrega a cliente (Día 2)

- Picking de salida, 5 unid, validar en Día 2.
- `move.value = -5 × 1710 = -8550 ARS`.
- Una salida (costo promedio) se valúa al costo en moneda vigente antes del movimiento: `value_in_currency = -5 × 1.508335 ≈ -7.54 USD`. No es una conversión por la tasa del picking ni de la fecha.
- Producto: `qty = 15`, `total_value_in_currency = 22.63`. `standard_price_in_currency` no cambia con una salida: **1.51**.

**Landed cost aplicado a una salida (caso límite)**: la vista de Landed Costs acepta pickings de salida, pero el core nunca suma ese costo a `move.value` de una salida. Por paridad, el módulo tampoco suma `lc_value_in_currency` ahí (`test_lc_on_out_move_does_not_pollute_value_in_currency`).

### Op 5 — Devolución del cliente (Día 3)

- Devolver 2 unid del picking de Op 4, validar en Día 3, sin cotización manual.
- `move.value = 2 × 1710 = 3420 ARS` (el core devuelve al valor con que salió).
- La devolución de cliente vuelve al valor en moneda con que salió, proporcional a la cantidad, como el core en moneda de compañía (`_get_value_from_returns`): `value_in_currency = 7.54 × 2 / 5 ≈ 3.02 USD`. No se convierte a la tasa del Día 3: eso degradaba el promedio en USD sin que cambie en ARS.
- Producto: `qty = 17`, `total_value_in_currency = 25.65`, `standard_price_in_currency = 1.51`.

### Op 6 — Ajuste de inventario +3 (Día 3)

- Ajuste vía `stock.quant` de 17 a 20: genera un `stock.move` **sin `picking_id`**.
- `move.value = 3 × 1710 = 5130 ARS` (el core valúa el ajuste al `standard_price` vigente).
- En moneda, el ajuste sin picking se valúa al costo en moneda vigente: `value_in_currency = 3 × 1.509 ≈ 4.53 USD`. Preserva el promedio en USD como el core lo preserva en ARS.
- Producto: `qty = 20`, `total_value_in_currency = 30.18` (`value_in_currency` se guarda redondeado a 0.01 y el recálculo acumula ese redondeo), `standard_price_in_currency = 1.51`.

### Op 7 — Ajuste de inventario -2 (Día 3)

- Ajuste de 20 a 18: movimiento sin picking, de salida.
- `move.value = -2 × 1710 = -3420 ARS`; `value_in_currency ≈ -3.02 USD`.
- Producto: `qty = 18`, `total_value_in_currency = 27.16`, `standard_price_in_currency = 1.51`.

## Suite de tests

`common.py` arma la compañía en ARS, la moneda secundaria con las tasas de los días 1, 2 y 3, la categoría con su cuenta de valuación propia, el producto P y los helpers de recepción, entrega, devolución, ajuste de inventario y landed cost. Saca la moneda secundaria de cualquier otra categoría (la demo del módulo le pone una), porque los tests del módulo inerte leen toda la compañía.

| Archivo | Qué cubre |
| --- | --- |
| `test_combined_walkthrough.py` | El walkthrough Op 1 → 7 de este documento. Test de regresión maestro. |
| `test_delivery_and_return.py` | Op 4 y Op 5: la entrega no cambia el costo en moneda; la devolución vuelve al valor con que salió. |
| `test_inventory_adjustment.py` | Op 6 y Op 7: los ajustes sin picking preservan el promedio en moneda; el valor manual en moneda manda. |
| `test_landed_cost_currency.py` | Op 2: tasa del LC, tasa de la fecha sin cotización manual, valor original en moneda tomado del movimiento, productos sin moneda en el LC, LC sobre una salida. |
| `test_purchase_value_in_currency.py` | Compras: valor en moneda desde la factura o la orden, factura en otra moneda, facturación parcial, cotización manual en compras en la moneda de valuación, recepción antes de una factura de fecha anterior. |
| `test_receipt_before_bill.py` | Recepción sin facturar de una orden en una tercera moneda: usa la cotización del remito. |
| `test_fifo_value_in_currency.py` | FIFO: cada capa conserva su valor en moneda, las salidas consumen las más viejas, los quants coinciden con el producto, y un producto compartido entre compañías se convierte a la tasa. |
| `test_correction_in_currency.py` | Recálculo hacia atrás de 20 en promedio, FIFO y estándar: el valor en moneda de las salidas posteriores lo sigue. En FIFO, corregir una moneda no mueve la otra. |
| `test_manual_value_in_currency.py` | Un ajuste manual del valor en moneda llega al movimiento y al recálculo. |
| `test_move_adjustment_default.py` | Default de un `product.value` sobre un movimiento sin importe. |
| `test_previous_value_in_currency.py` | `previous_value_in_currency` y `delta_in_currency` de `product.value`. |
| `test_revaluation_criterion_in_currency.py` | Un ajuste que movió solo el valor en moneda cuenta como revalorización en el reporte. |
| `test_inventory_value_in_currency.py` | Lo que aporta cada movimiento al valor de inventario en moneda. |
| `test_multicompany_currency.py` | Moneda de valuación company-dependent: cada compañía usa la suya. |
| `test_inert_without_valuation_currency.py` | Sin ninguna categoría con moneda secundaria, el módulo no cambia nada. |
| `test_entry_amount_currency.py` | Importe en moneda en el asiento de un movimiento hacia o desde una ubicación con cuenta propia, y en el del landed cost. |
| `test_price_difference_in_currency.py` | Diferencia de precio con costo estándar: con factura en la moneda de valuación sale también en moneda; con factura en pesos, como el core. |
| `test_closing_amount_currency.py` | Cierre de la valuación: importe en moneda por producto, cuenta compartida con productos sin moneda, importe en moneda con los pesos ya cuadrados o en sentido contrario, cuadre en las dos monedas al centavo. |
| `test_accrual_amount_currency.py` | Provisiones del cierre: compra en la moneda de valuación, en otra moneda, facturada sin recibir, reversión, cuenta compartida; venta entregada sin facturar y facturada sin entregar (requiere `sale_stock`). |
| `test_cogs_amount_currency.py` | Costo de venta: importe en moneda en la línea de stock de la factura, antes y después de la entrega, FIFO, correcciones, período bloqueado, nota de crédito, cuenta con dos monedas (requiere `sale_stock`). |
| `test_wizard_amount_currency.py` | Asistente de valorización: importe en moneda por línea y total. |
| `test_replenishment_cost_average_in_currency.py` | Costo de reposición "promedio en moneda", con la regla de reposición sobre el importe convertido. |
| `test_avco_report_uom.py` | El reporte de auditoría AVCO informa la cantidad en la unidad de referencia del producto. |

## Datos y precisión

- Para tasas inversas redondas (1000, 1200, 1500), `currency_rate = 1/n` da decimales no exactos: tolerar `± 0.01 USD` en asserts (`self.assertAlmostEqual(..., places=2)`).
- `value_in_currency` y `total_value_in_currency` se redondean según la moneda (0.01), y el recálculo acumula ese redondeo (ver Op 6).

## Casos no cubiertos (pendientes)

- Multi-warehouse y `ratio_by_product_id`.
- Lot-valuated: testear que no rompa.
- Dropship: `is_dropship and (is_in or is_out)`.
- `valuation_currency_id == company.currency_id`: caminos atajo en `stock_landed_cost._compute_amounts_in_currency`.
- Provisiones con dos compañías con distinta moneda de valuación para la misma categoría.
