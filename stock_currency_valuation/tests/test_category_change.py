from odoo.tests.common import TransactionCase, tagged

from .common import set_on_hand


@tagged("post_install", "-at_install")
class TestCategoryChange(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        usd = cls.env.ref("base.USD")
        categ_vals = {
            "property_cost_method": "average",
            "property_valuation": "manual_periodic",
            "valuation_currency_id": usd.id,
        }
        cls.categ = cls.env["product.category"].create({"name": "Repuestos", **categ_vals})
        cls.other_categ = cls.env["product.category"].create({"name": "Otros repuestos", **categ_vals})
        cls.product = (
            cls.env["product.product"]
            .create({"name": "Repuesto a costo 0", "is_storable": True, "categ_id": cls.categ.id})
            .with_company(cls.env.company)
        )
        # a spare part that comes in at cost 0 and goes out: both layers at 0 in pesos and in USD
        order = cls.env["purchase.order"].create(
            {
                "partner_id": cls.env["res.partner"].create({"name": "Proveedor"}).id,
                "order_line": [(0, 0, {"product_id": cls.product.id, "product_qty": 2.0, "price_unit": 0.0})],
            }
        )
        order.button_confirm()
        order.picking_ids.button_validate()
        set_on_hand(cls.env, cls.product, 1.0)
        cls.layers = cls.env["stock.valuation.layer"].search([("product_id", "=", cls.product.id)])
        cls.env.flush_all()
        # a later USD cost; an outgoing layer recomputed now would take it
        cls.product.standard_price_in_currency = 50.0

    def assertLayersKeepUsd(self):
        self.env.flush_all()
        self.layers.invalidate_recordset()
        self.assertEqual(len(self.layers), 2)
        for layer in self.layers:
            self.assertAlmostEqual(layer.value, 0.0, places=2)
            self.assertAlmostEqual(layer.value_in_currency, 0.0, places=2)

    def test_writing_same_category_keeps_layer_usd(self):
        """Volver a escribir la categoria, como una importacion de productos, no revalua capas existentes."""
        self.assertLayersKeepUsd()
        self.product.product_tmpl_id.write({"categ_id": self.categ.id})
        # before, the outgoing layer took today's cost: -1 x 50
        self.assertLayersKeepUsd()

    def test_changing_category_keeps_layer_usd(self):
        """Cambiar a otra categoria valuada en la misma moneda no revalua capas existentes."""
        self.assertLayersKeepUsd()
        self.product.product_tmpl_id.categ_id = self.other_categ
        self.assertLayersKeepUsd()
        self.assertEqual(self.layers.categ_id, self.other_categ)
