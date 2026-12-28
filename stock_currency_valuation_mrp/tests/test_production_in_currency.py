import unittest

from freezegun import freeze_time
from odoo import Command
from odoo.addons.stock_currency_valuation.tests.common import TestStockCurrencyValuationCommon
from odoo.tests import Form, tagged


@tagged("post_install", "-at_install")
class TestProductionInCurrency(TestStockCurrencyValuationCommon):
    """A manufactured product comes in, in currency, at the value in currency of what it
    consumed, as the core values it in company currency, not at its previous average."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fifo_category = cls.category.copy({"name": "Fifo real_time SCV", "property_cost_method": "fifo"})
        cls.fifo_category.with_company(cls.company).valuation_currency_id = cls.secondary_currency
        cls.fifo_category.with_company(cls.company).property_stock_valuation_account_id = cls.valuation_account

    def _finished_product(self, name, category):
        return self.env["product.product"].create(
            {"name": name, "is_storable": True, "categ_id": category.id, "uom_id": self.uom_unit.id}
        )

    def _produce(self, finished, byproduct=None, cost_share=0, extra_cost=0):
        """Make 1 finished product out of 2 components on day 3 (rate 1500)."""
        bom = self.env["mrp.bom"].create(
            {
                "product_tmpl_id": finished.product_tmpl_id.id,
                "product_qty": 1,
                "bom_line_ids": [Command.create({"product_id": self.product.id, "product_qty": 2})],
                "byproduct_ids": byproduct
                and [Command.create({"product_id": byproduct.id, "product_qty": 1, "cost_share": cost_share})],
            }
        )
        with freeze_time(self.DAY_3):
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
        # Components at USD 1 each (received at 1000); produced on a day of 1500
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        for category in (self.fifo_category, self.category):
            with self.subTest(cost_method=category.property_cost_method):
                finished = self._finished_product(f"Mesa {category.property_cost_method}", category)
                production = self._produce(finished)
                move = production.move_finished_ids
                self._assert_almost(move.value, 2000.0)
                self._assert_almost(move.value_in_currency, 2.0)
                finished = finished.with_company(self.company)
                self._assert_almost(finished.total_value_in_currency, 2.0)
                self._assert_almost(finished.standard_price_in_currency, 2.0)

    def test_extra_cost_is_converted_and_shared_with_the_byproduct(self):
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        finished = self._finished_product("Mesa", self.fifo_category)
        byproduct = self._finished_product("Viruta", self.category)

        production = self._produce(finished, byproduct=byproduct, cost_share=25, extra_cost=300)

        # USD 2 of components plus 300 of extra cost at 1500 (USD 0.20): 75% / 25%
        finished_move = production.move_finished_ids.filtered(lambda m: m.product_id == finished)
        byproduct_move = production.move_finished_ids.filtered(lambda m: m.product_id == byproduct)
        self._assert_almost(finished_move.value, 1725.0)
        self._assert_almost(finished_move.value_in_currency, 1.65)
        self._assert_almost(byproduct_move.value, 575.0)
        self._assert_almost(byproduct_move.value_in_currency, 0.55)

    def test_subcontracted_service_at_the_receipt_rate(self):
        """The subcontractor's service comes in at the rate of the receipt, like any other
        purchase, not at the rate of the day: USD 2 of components plus 500 at 1000."""
        if "is_subcontract" not in self.env["stock.move"]._fields:
            raise unittest.SkipTest("mrp_subcontracting is not installed")
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        for category in (self.fifo_category, self.category):
            with self.subTest(cost_method=category.property_cost_method):
                finished = self._finished_product(f"Mesa {category.property_cost_method}", category)
                self.env["mrp.bom"].create(
                    {
                        "product_tmpl_id": finished.product_tmpl_id.id,
                        "product_qty": 1,
                        "type": "subcontract",
                        "subcontractor_ids": [Command.set(self.vendor.ids)],
                        "bom_line_ids": [Command.create({"product_id": self.product.id, "product_qty": 2})],
                    }
                )
                with freeze_time(self.DAY_3):
                    order = self.env["purchase.order"].create(
                        {
                            "partner_id": self.vendor.id,
                            "order_line": [
                                Command.create(
                                    {
                                        "product_id": finished.id,
                                        "product_qty": 1,
                                        "price_unit": 500,
                                        "product_uom_id": self.uom_unit.id,
                                    }
                                )
                            ],
                        }
                    )
                    order.button_confirm()
                    receipt = order.picking_ids
                    receipt.inverse_currency_rate = self.INVERSE_D1
                    receipt.move_ids.quantity = 1
                    receipt.move_ids.picked = True
                    receipt.button_validate()
                production = self.env["mrp.production"].search([("product_id", "=", finished.id)])
                self.assertEqual(production.state, "done")
                move = production.move_finished_ids
                self._assert_almost(move.value, 2500.0)
                self._assert_almost(move.value_in_currency, 2.5)
                self._assert_almost(finished.with_company(self.company).total_value_in_currency, 2.5)
