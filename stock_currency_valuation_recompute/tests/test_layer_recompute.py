<<<<<<< HEAD
||||||| MERGE BASE
=======
from odoo import fields
from odoo.addons.stock_currency_valuation.tests.common import (
    bill_with_price_difference,
    has_purchase_journal,
    receive_purchase,
)
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

MODEL_LOGGER = "odoo.addons.stock_currency_valuation_recompute.models.stock_valuation_layer_recompute"


@tagged("post_install", "-at_install")
class TestLayerRecompute(TransactionCase):
    def test_recompute_detects_out_valued_with_stale_cost(self):
        """Una salida valuada con el costo en moneda desactualizado tiene que salir marcada."""
        product, revaluation_layer = self._make_product_with_drift("Producto valuado en moneda")

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()

        self.assertEqual(recompute.state, "in_process", "Tiene que haber detectado diferencias")
        self.assertTrue(recompute.line_ids, "Tiene que armar una linea por layer")
        self.assertAlmostEqual(recompute.initial_amount_in_currency, 10.0, places=2)
        # el recalculo reparte los 50 USD de la revaluacion sobre las 10 unidades
        self.assertAlmostEqual(recompute.final_amount_in_currency, 15.0, places=2)
        self.assertTrue(
            recompute.line_ids.filtered("need_changes"),
            "La salida valuada con el costo viejo tiene que quedar marcada para ajustar",
        )
        # el ajuste manual y todo lo anterior se respeta: solo se toca lo posterior
        adjustment = recompute.line_ids.filtered(lambda x: x.layer_id == revaluation_layer)
        self.assertTrue(adjustment, "El ajuste manual tiene que aparecer como linea")
        self.assertFalse(adjustment.need_changes, "El ajuste manual no se toca")
        self.assertEqual(
            recompute.last_manual_svl_id,
            revaluation_layer,
            "Tiene que detectar el ajuste manual sin importar quien lo cargo",
        )
        for line in recompute.line_ids.filtered("need_changes"):
            self.assertGreater(
                line.layer_id.id, revaluation_layer.id, "Solo se marcan layers posteriores al ajuste manual"
            )

        # los layers que no se van a escribir avanzan el promedio con su valor registrado,
        # para que el costo final cierre contra lo que efectivamente queda en la base
        for line in recompute.line_ids.filtered(lambda x: not x.need_changes):
            self.assertEqual(
                line.new_value_in_currency,
                line.layer_value_in_currency,
                "Un layer que no se escribe no puede aportar al promedio un valor distinto al registrado",
            )
            self.assertEqual(line.new_value, line.layer_value)

    def test_compute_lines_multi_processes_every_selected_record(self):
        """El boton de la lista recalcula cada registro de la seleccion, no solo el primero."""
        Recompute = self.env["stock.valuation.layer.recompute"]
        recomputes = Recompute.create(
            [
                {"company_id": self.env.company.id, "product_id": self._make_product_with_layer("Producto A").id},
                {"company_id": self.env.company.id, "product_id": self._make_product_with_layer("Producto B").id},
            ]
        )

        recomputes.action_compute_lines_multi()

        for recompute in recomputes:
            self.assertTrue(recompute.line_ids, "Cada registro seleccionado tiene que quedar recalculado")
            self.assertNotEqual(recompute.state, "draft")

    @mute_logger(MODEL_LOGGER)
    def test_compute_lines_multi_isolates_the_record_that_fails(self):
        """Un producto no soportado no puede tirar abajo el recalculo de toda la seleccion."""
        Recompute = self.env["stock.valuation.layer.recompute"]
        failing = Recompute.create(
            {"company_id": self.env.company.id, "product_id": self._make_product("Por lote", by_lot=True).id}
        )
        healthy = Recompute.create(
            {"company_id": self.env.company.id, "product_id": self._make_product_with_layer("Producto sano").id}
        )

        (failing | healthy).action_compute_lines_multi()

        self.assertEqual(failing.state, "error")
        self.assertTrue(failing.revaluation_error, "Tiene que quedar el motivo a la vista")
        self.assertTrue(healthy.line_ids, "El que falla no puede arrastrar al resto de la seleccion")

    def test_queue_revaluation_has_no_limit(self):
        """Encolar es una escritura de estado: no hay tope de cuantos se pueden mandar."""
        recomputes = self.env["stock.valuation.layer.recompute"].create(
            [{"company_id": self.env.company.id} for _unused in range(35)]
        )
        recomputes.state = "in_process"

        recomputes.action_queue_revaluation()

        self.assertEqual(set(recomputes.mapped("state")), {"revaluating"})

    def test_cron_drains_the_queue(self):
        """El cron aplica lo encolado y lo deja en done."""
        recompute = self._make_computed_recompute("Producto A")
        recompute.action_queue_revaluation()

        self.env["stock.valuation.layer.recompute"]._cron_revaluate_queued()

        self.assertEqual(recompute.state, "done")

    def test_cron_respects_a_record_taken_out_of_the_queue(self):
        """Si lo cancelan despues de encolarlo, el cron no lo aplica igual."""
        Recompute = self.env["stock.valuation.layer.recompute"]
        stays = self._make_computed_recompute("Producto A")
        cancelled = self._make_computed_recompute("Producto B")
        (stays | cancelled).action_queue_revaluation()
        cancelled.action_cancel()

        Recompute._cron_revaluate_queued()

        self.assertEqual(cancelled.state, "cancel", "Cancelar tiene que sacarlo de la cola de verdad")
        self.assertEqual(stays.state, "done")

    def test_a_record_without_lines_cannot_be_revaluated(self):
        """Aplicar sin lineas calculadas pondria el costo del producto en cero."""
        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": self._make_product("Producto A").id}
        )
        recompute.state = "in_process"

        with self.assertRaises(UserError):
            recompute.action_manual_slv_revaluation()

    def test_a_failed_compute_cannot_be_queued_for_revaluation(self):
        """Un registro que quedo en error por el recalculo no se encola: hay que recalcular."""
        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": self._make_product("Producto A").id}
        )
        recompute.write({"state": "error", "revaluation_error": "fallo el recalculo"})

        with self.assertRaises(UserError):
            recompute.action_queue_revaluation()

    def test_a_retry_that_works_clears_the_previous_error(self):
        """El motivo de una falla vieja no puede sobrevivir a un recalculo exitoso."""
        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": self._make_product_with_layer("Producto A").id}
        )
        recompute.write({"state": "error", "revaluation_error": "fallo la vez pasada"})

        recompute.action_compute_lines()

        self.assertFalse(recompute.revaluation_error, "Un registro sano no puede mostrar un motivo de falla")

    def test_queue_revaluation_skips_records_already_applied(self):
        """Encolar en masa no vuelve a mandar un registro ya aplicado."""
        recompute = self.env["stock.valuation.layer.recompute"].create({"company_id": self.env.company.id})
        recompute.state = "done"

        with self.assertRaises(UserError):
            recompute.action_queue_revaluation()

    def test_layers_in_a_locked_period_are_not_proposed_for_change(self):
        """Lo que el bloqueo fiscal no deja escribir tampoco se propone.

        Revaluar es todo o nada por registro, asi que una sola linea en periodo cerrado
        hace fallar la correccion entera del producto, incluida la parte aplicable.
        """
        product, _adjustment = self._make_product_with_drift("Producto A")
        self._close_period_up_to(fields.Date.today())

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()

        self.assertTrue(recompute.line_ids, "Las lineas se arman igual, para poder mirarlas")
        self.assertFalse(
            recompute.line_ids.filtered("need_changes"),
            "Ninguna capa del periodo cerrado se puede proponer para ajuste",
        )
        self.assertEqual(set(recompute.line_ids.mapped("svl_type")), {"locked period"})

    def test_the_floor_can_be_moved_forward_from_the_context(self):
        """El script puede acotar una corrida a un periodo mas chico que el bloqueo."""
        product, _adjustment = self._make_product_with_drift("Producto A")
        Recompute = self.env["stock.valuation.layer.recompute"]

        without_floor = Recompute.create({"company_id": self.env.company.id, "product_id": product.id})
        without_floor.action_compute_lines()
        self.assertTrue(without_floor.line_ids.filtered("need_changes"), "Sin piso hay ajustes")

        with_floor = Recompute.create({"company_id": self.env.company.id, "product_id": product.id})
        with_floor.with_context(recompute_from_date=fields.Date.today()).action_compute_lines()

        self.assertFalse(
            with_floor.line_ids.filtered("need_changes"),
            "Con el piso en hoy, las capas de hoy quedan fuera del ajuste",
        )

    def test_the_floor_cannot_be_moved_back_before_the_lock(self):
        """El contexto no puede aflojar el bloqueo: proponer bajo el es lo que se evita."""
        product, _adjustment = self._make_product_with_drift("Producto A")
        self._close_period_up_to(fields.Date.today())

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.with_context(recompute_from_date="2020-01-01").action_compute_lines()

        self.assertFalse(
            recompute.line_ids.filtered("need_changes"),
            "El bloqueo manda por sobre el contexto",
        )

    def test_recompute_rebuilds_a_wrong_price_difference_without_touching_the_bill(self):
        """Una diferencia de precio mal valuada en moneda se recalcula desde la factura, sin tocar la factura."""
        if not has_purchase_journal(self.env):
            self.skipTest("La compañia no tiene diario de compras")
        product = self._make_product("Producto con diferencia mal valuada")
        bill = bill_with_price_difference(self.env, product)
        pdiff = bill.stock_valuation_layer_ids
        # what the previous computation left: taxed total of all billed units, cost not moved
        pdiff.value_in_currency = 36.40
        product.with_context(disable_auto_svl=True).standard_price_in_currency = 52.02
        bill_amount = bill.invoice_line_ids.amount_currency

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()
        line = recompute.line_ids.filtered(lambda x: x.layer_id == pdiff)
        self.assertTrue(line.need_changes)
        self.assertAlmostEqual(line.new_value_in_currency, -36.12, places=2)
        self.assertAlmostEqual(recompute.final_amount_in_currency, 46.0, places=2)

        recompute.action_manual_slv_revaluation()
        self.assertAlmostEqual(pdiff.value_in_currency, -36.12, places=2)
        self.assertAlmostEqual(product.standard_price_in_currency, 46.0, places=2)
        # the price difference entry is the bill: it is not rewritten
        self.assertEqual(bill.state, "posted")
        self.assertAlmostEqual(bill.invoice_line_ids.amount_currency, bill_amount, places=2)

    def test_price_difference_is_measured_against_the_corrected_receipt(self):
        """Si la recepcion tambien estaba mal, la diferencia de la factura se mide contra la recepcion corregida."""
        if not has_purchase_journal(self.env):
            self.skipTest("La compañia no tiene diario de compras")
        product = self._make_product("Producto con recepcion y diferencia mal valuadas")
        bill = bill_with_price_difference(self.env, product)
        pdiff = bill.stock_valuation_layer_ids
        receipt = pdiff.stock_valuation_layer_id
        receipt.value_in_currency = 600.0
        pdiff.value_in_currency = 36.40

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()
        receipt_line = recompute.line_ids.filtered(lambda x: x.layer_id == receipt)
        pdiff_line = recompute.line_ids.filtered(lambda x: x.layer_id == pdiff)
        self.assertAlmostEqual(receipt_line.new_value_in_currency, 520.2, places=2)
        # (46 - 52.02) x 6, not (46 - 60) x 6 against the wrong receipt
        self.assertAlmostEqual(pdiff_line.new_value_in_currency, -36.12, places=2)
        self.assertAlmostEqual(recompute.final_amount_in_currency, 46.0, places=2)

    def test_price_difference_stores_the_quantity_it_corrected(self):
        """The bill stores on its price difference the quantity on hand it corrected."""
        if not has_purchase_journal(self.env):
            self.skipTest("La compañia no tiene diario de compras")
        product = self._make_product("Producto con cantidad corregida guardada")
        pdiff = bill_with_price_difference(self.env, product).stock_valuation_layer_ids
        self.assertEqual(pdiff.pdiff_quantity, 6.0)

    def test_old_price_difference_is_guessed_once_and_kept(self):
        """An old price difference guesses its quantity once; the next run reads it even if the receipt changed."""
        if not has_purchase_journal(self.env):
            self.skipTest("La compañia no tiene diario de compras")
        product = self._make_product("Producto con diferencia anterior al campo")
        pdiff = bill_with_price_difference(self.env, product).stock_valuation_layer_ids
        receipt = pdiff.stock_valuation_layer_id
        # created before the field existed, and badly valued in currency
        pdiff.pdiff_quantity = 0.0
        pdiff.value_in_currency = 36.40

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()
        recompute.action_manual_slv_revaluation()
        self.assertEqual(pdiff.pdiff_quantity, 6.0)
        self.assertAlmostEqual(pdiff.value_in_currency, -36.12, places=2)

        # a later rewrite of the receipt would change a guessed quantity
        receipt.value = receipt.value * 0.9
        again = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        again.action_compute_lines()
        pdiff_line = again.line_ids.filtered(lambda x: x.layer_id == pdiff)
        self.assertAlmostEqual(pdiff_line.new_value_in_currency, -36.12, places=2)
        self.assertFalse(pdiff_line.need_changes)

    def test_impossible_guess_keeps_the_current_value(self):
        """An old price difference whose receipt was rewritten keeps its value instead of storing a wrong quantity."""
        if not has_purchase_journal(self.env):
            self.skipTest("La compañia no tiene diario de compras")
        product = self._make_product("Producto con recepcion reescrita")
        pdiff = bill_with_price_difference(self.env, product).stock_valuation_layer_ids
        receipt = pdiff.stock_valuation_layer_id
        pdiff.pdiff_quantity = 0.0
        # 46.82 per unit against a bill at 46: the guess gives 44 units out of 10 received
        receipt.value = receipt.value * 0.9

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()
        pdiff_line = recompute.line_ids.filtered(lambda x: x.layer_id == pdiff)
        self.assertFalse(pdiff_line.pdiff_quantity)
        self.assertAlmostEqual(pdiff_line.new_value_in_currency, -36.12, places=2)
        self.assertFalse(pdiff_line.need_changes)

        recompute.action_manual_slv_revaluation()
        self.assertFalse(pdiff.pdiff_quantity)
        self.assertAlmostEqual(pdiff.value_in_currency, -36.12, places=2)

    def test_small_unit_difference_is_rounded_on_the_total(self):
        """A unit difference below a cent over many units keeps its value, as on creation."""
        self._use_ars_company()
        product = self._make_product("Producto con diferencia chica por unidad")
        order = receive_purchase(self.env, product, 1000.0, 52.02, self.env.ref("base.USD"))
        order.action_create_invoice()
        bill = order.invoice_ids
        bill.invoice_date = fields.Date.today()
        # 52.03 with 0.01% off: 52.024797 per unit, 0.004797 above the receipt
        bill.invoice_line_ids.write({"price_unit": 52.03, "discount": 0.01, "tax_ids": [(5,)]})
        bill.action_post()
        pdiff = bill.stock_valuation_layer_ids
        self.assertTrue(pdiff, "The bill must create a price difference")
        self.assertAlmostEqual(pdiff.value_in_currency, 4.80, places=2)

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()
        pdiff_line = recompute.line_ids.filtered(lambda x: x.layer_id == pdiff)
        self.assertAlmostEqual(pdiff_line.new_value_in_currency, 4.80, places=2)
        self.assertFalse(pdiff_line.need_changes)

    def _use_ars_company(self):
        """Switch to a new company in ARS with 1 USD = 1000 ARS, as customers value in USD."""
        ars = self.env.ref("base.ARS")
        ars.active = True
        company = self.env["res.company"].create({"name": "Compañía en ARS"})
        self.env.user.company_ids |= company
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[company.id]))
        self.env["account.chart.template"].try_loading("generic_coa", company)
        # the generic chart leaves the company in USD
        company.write(
            {
                "country_id": self.env.ref("base.ar").id,
                "currency_id": ars.id,
                # Argentine companies must round globally when the localization is installed
                "tax_calculation_rounding_method": "round_globally",
            }
        )
        self.env["stock.warehouse"].create({"name": "Depósito ARS", "code": "WARS", "company_id": company.id})
        self.env["res.currency.rate"].create(
            {
                "currency_id": self.env.ref("base.USD").id,
                "company_id": company.id,
                "name": fields.Date.today(),
                "rate": 0.001,
            }
        )

    def _close_period_up_to(self, lock_date):
        """Cierra el ejercicio hasta esa fecha, escribiendo el campo directo.

        No via `write`: el `_validate_locks` de Odoo rechaza cerrar un periodo que tenga
        lineas de extracto sin conciliar, y la data demo de la base de test las tiene. Eso
        es una precondicion del entorno, no lo que se esta probando, asi que se saltea.
        """
        self.env.cr.execute(
            "UPDATE res_company SET fiscalyear_lock_date = %s WHERE id = %s",
            (lock_date, self.env.company.id),
        )
        self.env.company.invalidate_recordset()

    def _make_computed_recompute(self, name):
        """Recompute ya calculado y con diferencias, o sea aplicable."""
        product, _revaluation_layer = self._make_product_with_drift(name)
        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.env.company.id, "product_id": product.id}
        )
        recompute.action_compute_lines()
        self.assertEqual(recompute.state, "in_process", "El fixture tiene que dar diferencias")
        return recompute

    def _make_product_with_drift(self, name):
        """Producto cuyo costo en moneda quedo desalineado de sus layers: el caso que el
        modulo repara. Devuelve el producto y el layer del ajuste manual."""
        company = self.env.company
        product = self._make_product_with_layer(name)
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)
        quant = self.env["stock.quant"].with_context(inventory_mode=True)

        # revaluacion que en 18.0 no impactaba la ficha: el layer queda en 50 USD
        # pero el costo en moneda del producto sigue en 10
        revaluation_layer = self.env["stock.valuation.layer"].create(
            {
                "company_id": company.id,
                "product_id": product.id,
                "description": "Manual Stock Valuation: test.",
                "value": 5000.0,
                "value_in_currency": 50.0,
                "quantity": 0,
            }
        )

        # salida de 2 unidades, valuada con el costo en moneda desactualizado
        domain = [("product_id", "=", product.id), ("location_id", "=", warehouse.lot_stock_id.id)]
        quant.search(domain).write({"inventory_quantity": 8.0})
        quant.search(domain).action_apply_inventory()
        return product, revaluation_layer

    def _make_product(self, name, by_lot=False):
        """Producto valuado en moneda, opcionalmente valuado por lote (caso no soportado)."""
        categ = self.env["product.category"].create(
            {
                "name": name,
                "property_cost_method": "average",
                "property_valuation": "manual_periodic",
                "valuation_currency_id": self.env.ref("base.USD").id,
            }
        )
        vals = {"name": name, "is_storable": True, "categ_id": categ.id}
        if by_lot:
            vals.update({"tracking": "lot", "lot_valuated": True})
        return self.env["product.product"].create(vals).with_company(self.env.company)

    def _make_product_with_layer(self, name):
        """Producto valuado en moneda con una capa de valuacion, lo minimo para recalcular."""
        product = self._make_product(name)
        product.standard_price = 1000.0
        product.standard_price_in_currency = 10.0
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        self.env["stock.quant"].with_context(inventory_mode=True).create(
            {
                "product_id": product.id,
                "location_id": warehouse.lot_stock_id.id,
                "inventory_quantity": 10.0,
            }
        ).action_apply_inventory()
        return product

>>>>>>> FORWARD PORTED
