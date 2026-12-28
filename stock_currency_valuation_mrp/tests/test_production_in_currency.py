from odoo import Command, fields
from odoo.addons.stock_currency_valuation.tests.common import receive_purchase
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestProductionInCurrency(TransactionCase):
    """A manufactured product comes in, in currency, at the value in currency of what it
    consumed, as the core values it in company currency, not at the rate of the day."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        usd = cls.env.ref("base.USD")
        cls.secondary_currency = usd if cls.company.currency_id != usd else cls.env.ref("base.EUR")
        cls.secondary_currency.active = True
        # Rate of the day: 1500 company currency units per unit
        cls.env["res.currency.rate"].create(
            {
                "name": fields.Date.today(),
                "rate": 1 / 1500,
                "currency_id": cls.secondary_currency.id,
                "company_id": cls.company.id,
            }
        )
        cls.categories = {
            cost_method: cls.env["product.category"].create(
                {
                    "name": f"Categoria {cost_method} en moneda",
                    "property_cost_method": cost_method,
                    "property_valuation": "manual_periodic",
                    "valuation_currency_id": cls.secondary_currency.id,
                }
            )
            for cost_method in ("average", "fifo")
        }
        cls.component = cls._new_product("Tabla", cls.categories["average"])
        # 10 components at 1000 each, received at a manual rate of 1000: 1 in currency each
        receive_purchase(cls.env, cls.component, 10.0, 1000.0, cls.company.currency_id, currency_rate=1 / 1000)

    @classmethod
    def _new_product(cls, name, category):
        return cls.env["product.product"].create({"name": name, "is_storable": True, "categ_id": category.id})

    def _produce(self, finished, byproduct=None, cost_share=0, extra_cost=0):
        """Make 1 finished product out of 2 components today."""
        bom_vals = {
            "product_tmpl_id": finished.product_tmpl_id.id,
            "product_qty": 1,
            "bom_line_ids": [Command.create({"product_id": self.component.id, "product_qty": 2})],
        }
        if byproduct:
            bom_vals["byproduct_ids"] = [
                Command.create({"product_id": byproduct.id, "product_qty": 3, "cost_share": cost_share})
            ]
        bom = self.env["mrp.bom"].create(bom_vals)
        production = self.env["mrp.production"].create(
            {"product_id": finished.id, "bom_id": bom.id, "product_qty": 1, "extra_cost": extra_cost}
        )
        production.action_confirm()
        form = Form(production)
        form.qty_producing = 1
        production = form.save()
        production.button_mark_done()
        self.assertEqual(production.state, "done")
        return production

    def test_finished_product_takes_the_components_value_in_currency(self):
        # Components at 1 in currency each; produced on a day of 1500
        for cost_method, category in self.categories.items():
            with self.subTest(cost_method=cost_method):
                finished = self._new_product(f"Mesa {cost_method}", category)
                production = self._produce(finished)
                layer = production.move_finished_ids.stock_valuation_layer_ids
                self.assertAlmostEqual(layer.value, 2000.0, places=2)
                # It used to come in at 2000 / 1500 = 1.33
                self.assertAlmostEqual(layer.value_in_currency, 2.0, places=2)
                self.assertAlmostEqual(finished.standard_price_in_currency, 2.0, places=2)
                # What goes out and what comes in match in both currencies: nothing left in WIP
                layers = (production.move_raw_ids + production.move_finished_ids).stock_valuation_layer_ids
                self.assertAlmostEqual(sum(layers.mapped("value")), 0.0, places=2)
                self.assertAlmostEqual(sum(layers.mapped("value_in_currency")), 0.0, places=2)

    def test_extra_cost_is_converted_and_shared_with_the_byproduct(self):
        finished = self._new_product("Mesa", self.categories["fifo"])
        byproduct = self._new_product("Viruta", self.categories["average"])

        production = self._produce(finished, byproduct=byproduct, cost_share=25, extra_cost=300)

        # 2 in currency of components plus 300 of extra cost at 1500 (0.20): 75% / 25%. The 3 units
        # of byproduct keep 0.55, not 3 x 0.18 from a rounded unit cost
        finished_layer = production.move_finished_ids.filtered(
            lambda m: m.product_id == finished
        ).stock_valuation_layer_ids
        byproduct_layer = production.move_finished_ids.filtered(
            lambda m: m.product_id == byproduct
        ).stock_valuation_layer_ids
        self.assertAlmostEqual(finished_layer.value, 1725.0, places=2)
        self.assertAlmostEqual(finished_layer.value_in_currency, 1.65, places=2)
        self.assertAlmostEqual(byproduct_layer.value, 575.0, places=2)
        self.assertAlmostEqual(byproduct_layer.value_in_currency, 0.55, places=2)
        self.assertAlmostEqual(byproduct.standard_price_in_currency, 0.55 / 3, places=4)

    def test_recompute_keeps_the_produced_value_in_currency(self):
        """The layer recompute values a produced layer like the order did, not at the rate of the day."""
        if "stock.valuation.layer.recompute" not in self.env:
            self.skipTest("stock_currency_valuation_recompute is not installed")
        finished = self._new_product("Mesa", self.categories["average"])
        production = self._produce(finished)

        recompute = self.env["stock.valuation.layer.recompute"].create(
            {"company_id": self.company.id, "product_id": finished.id}
        )
        recompute.action_compute_lines()

        line = recompute.line_ids.filtered(
            lambda x: x.layer_id == production.move_finished_ids.stock_valuation_layer_ids
        )
        # It used to take it back to 2000 / 1500 = 1.33
        self.assertAlmostEqual(line.new_value_in_currency, 2.0, places=2)
        self.assertFalse(line.need_changes)
        self.assertAlmostEqual(recompute.final_amount_in_currency, 2.0, places=2)
