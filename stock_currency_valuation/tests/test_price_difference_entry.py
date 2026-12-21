from odoo.tests.common import TransactionCase, tagged

from .common import bill_receipt, has_purchase_journal, receive_purchase


@tagged("post_install", "-at_install")
class TestPriceDifferenceEntry(TransactionCase):
    """Cada moneda de una diferencia de precio va por su lado, aunque la capa tenga signos opuestos."""

    def _setup_real_time_product(self):
        company = self.env.company
        if not has_purchase_journal(self.env):
            self.skipTest("La compañia no tiene diario de compras")
        usd = self.env.ref("base.USD")
        foreign = self.env.ref("base.EUR") if company.currency_id == usd else usd
        foreign.active = True
        categ = self.env["product.category"].create(
            {
                "name": "Categoria en tiempo real valuada en moneda",
                "property_cost_method": "average",
                "property_valuation": "real_time",
                "valuation_currency_id": foreign.id,
            }
        )
        if not categ.property_stock_valuation_account_id or not categ.property_stock_account_input_categ_id:
            self.skipTest("La compañia no tiene cuentas de valuacion de stock")
        product = (
            self.env["product.product"]
            .create({"name": "Producto con diferencia de precio", "is_storable": True, "categ_id": categ.id})
            .with_company(company)
        )
        return categ, product, foreign

    def _check_entries(self, categ, product, bill):
        layers = self.env["stock.valuation.layer"].search([("product_id", "=", product.id)])
        valuation = categ.property_stock_valuation_account_id
        valuation_lines = layers.account_move_id.line_ids.filtered(lambda line: line.account_id == valuation)
        # control 1 y 2: la cuenta de valuacion lleva lo mismo que las capas, en cada moneda
        self.assertAlmostEqual(sum(valuation_lines.mapped("balance")), sum(layers.mapped("value")), places=2)
        self.assertAlmostEqual(
            sum(valuation_lines.mapped("amount_currency")), sum(layers.mapped("value_in_currency")), places=2
        )
        # control 3: cada asiento cierra en las dos monedas
        for layer in layers:
            lines = layer.account_move_id.line_ids
            self.assertAlmostEqual(sum(lines.mapped("balance")), 0.0, places=2)
            self.assertAlmostEqual(sum(lines.mapped("amount_currency")), 0.0, places=2)
        return layers.filtered(lambda layer: layer.account_move_line_id.move_id == bill)

    def test_opposite_sign_difference(self):
        """Factura a mas USD pero con cotizacion mas baja: la capa suma USD y resta pesos."""
        categ, product, foreign = self._setup_real_time_product()
        order = receive_purchase(self.env, product, 10.0, 100.0, foreign, currency_rate=1 / 1450.0)
        bill = bill_receipt(self.env, order, 110.0, 1000.0)

        pdiff = self._check_entries(categ, product, bill)
        self.assertEqual(len(pdiff), 1)
        self.assertAlmostEqual(pdiff.value, -350000.0, places=2)
        self.assertAlmostEqual(pdiff.value_in_currency, 100.0, places=2)
        valuation_lines = pdiff.account_move_id.line_ids.filtered(
            lambda line: line.account_id == categ.property_stock_valuation_account_id
        )
        self.assertAlmostEqual(sum(valuation_lines.mapped("balance")), -350000.0, places=2)
        self.assertAlmostEqual(sum(valuation_lines.mapped("amount_currency")), 100.0, places=2)

    def test_same_sign_difference(self):
        """Factura a mas USD y con la misma cotizacion: las dos monedas suben y siguen cerrando."""
        categ, product, foreign = self._setup_real_time_product()
        order = receive_purchase(self.env, product, 10.0, 100.0, foreign, currency_rate=1 / 1450.0)
        bill = bill_receipt(self.env, order, 110.0, 1450.0)

        pdiff = self._check_entries(categ, product, bill)
        self.assertEqual(len(pdiff), 1)
        self.assertAlmostEqual(pdiff.value, 145000.0, places=2)
        self.assertAlmostEqual(pdiff.value_in_currency, 100.0, places=2)
