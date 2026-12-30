import unittest

from freezegun import freeze_time
from odoo import Command
from odoo.addons.stock_currency_valuation.tests.common import TestStockCurrencyValuationCommon
from odoo.tests import Form, new_test_user, tagged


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
                "extra_cost": extra_cost,
                "bom_line_ids": [Command.create({"product_id": self.product.id, "product_qty": 2})],
                "byproduct_ids": byproduct
                and [Command.create({"product_id": byproduct.id, "product_qty": 1, "cost_share": cost_share})],
            }
        )
        with freeze_time(self.DAY_3):
            production = self.env["mrp.production"].create(
                {"product_id": finished.id, "bom_id": bom.id, "product_qty": 1}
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

    def _subcontract(self, finished, inverse_rate, date_str, price_unit=500, currency=None):
        """Receive 1 finished product made by the subcontractor out of 2 components."""
        if "is_subcontract" not in self.env["stock.move"]._fields:
            raise unittest.SkipTest("mrp_subcontracting is not installed")
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": finished.product_tmpl_id.id,
                "product_qty": 1,
                "type": "subcontract",
                "subcontractor_ids": [Command.set(self.vendor.ids)],
                "bom_line_ids": [Command.create({"product_id": self.product.id, "product_qty": 2})],
            }
        )
        with freeze_time(date_str):
            order = self.env["purchase.order"].create(
                {
                    "partner_id": self.vendor.id,
                    "currency_id": (currency or self.company_currency).id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": finished.id,
                                "product_qty": 1,
                                "price_unit": price_unit,
                                "uom_id": self.uom_unit.id,
                                "tax_ids": [Command.clear()],
                            }
                        )
                    ],
                }
            )
            order.button_confirm()
            receipt = order.picking_ids
            if inverse_rate:
                receipt.inverse_currency_rate = inverse_rate
            receipt.move_ids.quantity = 1
            receipt.move_ids.picked = True
            receipt.button_validate()
        production = self.env["mrp.production"].search([("product_id", "=", finished.id)])
        self.assertEqual(production.state, "done")
        return order, production.move_finished_ids

    def _bill(self, order, date_str, price_unit, user=None):
        with freeze_time(date_str):
            bill = self.env["account.move"].browse(order.action_create_invoice()["res_id"])
            bill.invoice_date = date_str
            bill.invoice_line_ids.write({"price_unit": price_unit, "tax_ids": [Command.clear()]})
            self.env.flush_all()
            self.env.invalidate_all()
            bill.with_user(user or self.env.user).action_post()
        self.env.invalidate_all()
        return bill

    def test_subcontracted_service_at_the_receipt_rate(self):
        """The subcontractor's service comes in at the rate of the receipt, like any other
        purchase, not at the rate of the day: USD 2 of components plus 500 at 1000."""
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        for category in (self.fifo_category, self.category):
            with self.subTest(cost_method=category.property_cost_method):
                finished = self._finished_product(f"Mesa {category.property_cost_method}", category)
                _order, move = self._subcontract(finished, self.INVERSE_D1, self.DAY_3)
                self._assert_almost(move.value, 2500.0)
                self._assert_almost(move.value_in_currency, 2.5)
                self._assert_almost(finished.with_company(self.company).total_value_in_currency, 2.5)

    def test_subcontracted_service_billed_later_at_another_price(self):
        """The bill changes the service from 500 to 1500 and is dated a day of 1500: USD 2 of
        components plus USD 1 of service."""
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        finished = self._finished_product("Mesa", self.fifo_category)
        order, move = self._subcontract(finished, 0, self.DAY_2)
        self._assert_almost(move.value, 2500.0)
        self._assert_almost(move.value_in_currency, 2.42)

        self._bill(order, self.DAY_3, 1500.0)

        self._assert_almost(move.value, 3500.0)
        self._assert_almost(move.value_in_currency, 3.0)

    def test_subcontracted_service_in_the_valuation_currency(self):
        """A service bought at USD 3 counts as USD 3, billed or not, whatever the rate."""
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        finished = self._finished_product("Mesa", self.fifo_category)
        order, move = self._subcontract(finished, 0, self.DAY_2, price_unit=3, currency=self.secondary_currency)
        self._assert_almost(move.value, 5600.0)
        self._assert_almost(move.value_in_currency, 5.0)

        self._bill(order, self.DAY_3, 3)

        self._assert_almost(move.value, 6500.0)
        self._assert_almost(move.value_in_currency, 5.0)

    def test_component_corrected_in_currency_reaches_what_was_made_with_it(self):
        """A correction in currency only of a component already consumed goes on to the table
        made with it, to the set made with the table and to its delivery. The company
        currency stays as it was."""
        for category in (self.fifo_category, self.category):
            with self.subTest(cost_method=category.property_cost_method):
                self.product = self._finished_product(f"Tabla {category.property_cost_method}", category)
                component = self.product
                _picking, receipt = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
                table = self._finished_product(f"Mesa {category.property_cost_method}", category)
                table_move = self._produce(table).move_finished_ids
                self._produce(table)
                self.product = table
                table_set = self._finished_product(f"Juego {category.property_cost_method}", category)
                set_move = self._produce(table_set).move_finished_ids
                self.product = table_set
                _picking, delivery = self._delivery(1, "2024-01-04")
                self._assert_almost(set_move.value_in_currency, 4.0)
                self._assert_almost(delivery.value_in_currency, -4.0)

                receipt.value_manual_in_currency = 20.0

                self._assert_almost(component.with_company(self.company).standard_price_in_currency, 2.0)
                self._assert_almost(table_move.value_in_currency, 4.0)
                self._assert_almost(set_move.value_in_currency, 8.0)
                self._assert_almost(delivery.value_in_currency, -8.0)
                self._assert_almost(table_move.value, 2000.0)
                self._assert_almost(set_move.value, 4000.0)
                self._assert_almost(delivery.value, -4000.0)

    def test_component_billed_later_reaches_the_finished_product(self):
        """The bill of a component already consumed changes both amounts of what was made
        with it: 1200 a unit instead of 1000, at the rate typed on the receipt."""
        picking, _receipt = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        finished = self._finished_product("Mesa", self.fifo_category)
        move = self._produce(finished).move_finished_ids

        self._bill(picking.purchase_id, self.DAY_3, 1200.0)

        self._assert_almost(move.value, 2400.0)
        self._assert_almost(move.value_in_currency, 2.4)

    def test_component_billed_by_a_user_without_manufacturing(self):
        """Posting the bill of a product already delivered asks for no access to the
        manufacturing orders, with or without a second currency."""
        user = new_test_user(
            self.env,
            login="scv_mrp_billing",
            groups="account.group_account_invoice",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )
        for currency, value_in_currency in ((self.secondary_currency, -2.4), (self.env["res.currency"], 0.0)):
            with self.subTest(currency=currency.name):
                self.fifo_category.with_company(self.company).valuation_currency_id = currency
                self.product = self._finished_product("Tabla", self.fifo_category)
                picking, _receipt = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
                _picking, delivery = self._delivery(2, self.DAY_2)

                self._bill(picking.purchase_id, self.DAY_3, 1200.0, user=user)

                self._assert_almost(delivery.value, -2400.0)
                self._assert_almost(delivery.value_in_currency, value_in_currency)

    def test_component_received_before_the_secondary_currency(self):
        """FIFO stock received before its category had a secondary currency goes into the
        finished product at the rate of its receipt, not at zero."""
        category = self.fifo_category.with_company(self.company)
        category.valuation_currency_id = False
        self.product = self._finished_product("Tabla", self.fifo_category)
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        category.valuation_currency_id = self.secondary_currency

        move = self._produce(self._finished_product("Mesa", self.fifo_category)).move_finished_ids

        self._assert_almost(move.value, 2000.0)
        self._assert_almost(move.value_in_currency, 2.0)

    def test_new_cost_method_does_not_reach_what_was_made(self):
        """From FIFO to average the component consumed changes, but the core leaves what was
        made with it as it was: so does the value in currency."""
        self.product = self._finished_product("Tabla", self.fifo_category)
        self._purchase_receipt(2, 1000.0, self.INVERSE_D1, self.DAY_1)
        self._purchase_receipt(2, 3000.0, self.INVERSE_D1, self.DAY_1)
        production = self._produce(self._finished_product("Mesa", self.category))
        self._assert_almost(production.move_finished_ids.value_in_currency, 2.0)

        self.fifo_category.with_company(self.company).property_cost_method = "average"

        self._assert_almost(production.move_raw_ids.value, -4000.0)
        self._assert_almost(production.move_raw_ids.value_in_currency, -4.0)
        self._assert_almost(production.move_finished_ids.value, 2000.0)
        self._assert_almost(production.move_finished_ids.value_in_currency, 2.0)

    def test_unbuilt_component_comes_back_at_the_value_it_went_out_with(self):
        """The component goes out at USD 1 a unit and its cost changes before the unbuild:
        it comes back at USD 1 a unit, as the core does in company currency."""
        for category in (self.fifo_category, self.category):
            with self.subTest(cost_method=category.property_cost_method):
                self.product = self._finished_product(f"Tabla {category.property_cost_method}", category)
                self._purchase_receipt(2, 1000.0, self.INVERSE_D1, self.DAY_1)
                production = self._produce(self._finished_product("Mesa", category))
                self._purchase_receipt(2, 5000.0, self.INVERSE_D1, "2024-01-04")

                with freeze_time("2024-01-05"):
                    unbuild = Form(self.env["mrp.unbuild"])
                    unbuild.mo_id = production
                    unbuild = unbuild.save()
                    unbuild.action_validate()

                move = unbuild.produce_line_ids.filtered(lambda m: m.product_id == self.product)
                self._assert_almost(move.value, 2000.0)
                self._assert_almost(move.value_in_currency, 2.0)
                self._assert_almost(self._product().total_value_in_currency, 12.0)
