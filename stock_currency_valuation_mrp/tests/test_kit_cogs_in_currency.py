import unittest

from freezegun import freeze_time
from odoo import Command
from odoo.addons.stock_currency_valuation.tests.common import TestStockCurrencyValuationCommon
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestKitCogsInCurrency(TestStockCurrencyValuationCommon):
    """The cost of goods sold of a kit adds up its components in currency, as the core does
    in company currency. The category of the kit says whether it carries a currency."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "sale_id" not in cls.env["stock.picking"]._fields:
            raise unittest.SkipTest("sale_stock is not installed")
        cls.keyboard = cls.product
        cls.mouse = cls.product.copy({"name": "Mouse"})
        cls.kit = cls._create_kit("Combo", cls.category, cls.keyboard + cls.mouse)

    @classmethod
    def _create_kit(cls, name, category, components):
        kit = cls.env["product.product"].create(
            {
                "name": name,
                "is_storable": True,
                "categ_id": category.id,
                "uom_id": cls.uom_unit.id,
                "invoice_policy": "order",
            }
        )
        cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": kit.product_tmpl_id.id,
                "product_qty": 1,
                "type": "phantom",
                "bom_line_ids": [Command.create({"product_id": c.id, "product_qty": 1}) for c in components],
            }
        )
        return kit

    def _receive(self, product, price_unit, inverse_rate):
        self.product = product
        return self._purchase_receipt(10, price_unit, inverse_rate, self.DAY_1)[1]

    def _order(self, kit, qty=2):
        with freeze_time(self.DAY_2):
            order = self.env["sale.order"].create(
                {
                    "partner_id": self.customer.id,
                    "order_line": [Command.create({"product_id": kit.id, "product_uom_qty": qty, "price_unit": 5000})],
                }
            )
            order.action_confirm()
        return order

    def _deliver(self, order):
        with freeze_time(self.DAY_2):
            for move in order.picking_ids.move_ids:
                move.quantity = move.product_uom_qty
                move.picked = True
            order.picking_ids.button_validate()

    def _invoice(self, order):
        with freeze_time(self.DAY_3):
            invoice = order._create_invoices()
            invoice.invoice_date = self.DAY_3
            invoice.action_post()
        return invoice

    def _assert_cogs(self, invoice, balance, amount_currency, currency=None):
        cogs_lines = invoice.line_ids.filtered(lambda line: line.display_type == "cogs")
        stock_line = cogs_lines.filtered(lambda line: line.balance < 0)
        self._assert_almost(stock_line.balance, balance)
        self.assertEqual(stock_line.currency_id, currency or self.secondary_currency)
        self._assert_almost(stock_line.amount_currency, amount_currency)
        self.assertEqual((cogs_lines - stock_line).currency_id, self.company_currency)

    def test_kit_adds_up_its_components(self):
        # Keyboard at USD 1 and mouse at USD 0.25: each one at its own rate.
        for cost_method in ("average", "fifo"):
            with self.subTest(cost_method=cost_method):
                category = self.category.copy({"name": cost_method, "property_cost_method": cost_method})
                category.with_company(self.company).valuation_currency_id = self.secondary_currency
                category.with_company(self.company).property_stock_valuation_account_id = self.valuation_account
                keyboard = self.keyboard.copy({"categ_id": category.id})
                mouse = self.mouse.copy({"categ_id": category.id})
                self._receive(keyboard, 1000.0, 1000.0)
                self._receive(mouse, 500.0, 2000.0)
                order = self._order(self._create_kit("Combo", category, keyboard + mouse))
                self._deliver(order)
                self._assert_cogs(self._invoice(order), -3000.0, -2.5)

    def test_kit_of_a_single_component(self):
        self._receive(self.keyboard, 1000.0, 1000.0)
        order = self._order(self._create_kit("Pack", self.category, self.keyboard))
        self._deliver(order)
        self._assert_cogs(self._invoice(order), -2000.0, -2.0)

    def test_kit_invoiced_before_the_delivery(self):
        self._receive(self.keyboard, 1000.0, 1000.0)
        self._receive(self.mouse, 500.0, 1000.0)
        order = self._order(self.kit)
        invoice = self._invoice(order)
        self._deliver(order)
        self._assert_cogs(invoice, -3000.0, -3.0)

    def test_correction_of_a_component_reaches_the_kit(self):
        receipt = self._receive(self.keyboard, 1000.0, 1000.0)
        self._receive(self.mouse, 500.0, 1000.0)
        order = self._order(self.kit)
        self._deliver(order)
        invoice = self._invoice(order)
        receipt.value_manual_in_currency = 20.0
        self._assert_cogs(invoice, -3000.0, -5.0)

    def test_credit_note_brings_the_amount_back(self):
        self._receive(self.keyboard, 1000.0, 1000.0)
        self._receive(self.mouse, 500.0, 1000.0)
        order = self._order(self.kit)
        self._deliver(order)
        refund = self._invoice(order)._reverse_moves([{"invoice_date": self.DAY_3}])
        refund.action_post()
        stock_line = refund.line_ids.filtered(lambda line: line.display_type == "cogs" and line.balance > 0)
        self._assert_almost(stock_line.balance, 3000.0)
        self._assert_almost(stock_line.amount_currency, 3.0)

    def test_currency_comes_from_the_category_of_the_kit(self):
        """A kit in no currency stays in company currency. In a kit in currency, a component
        in no currency is converted at the date of its delivery (rate 1200)."""
        plain_category = self.category.copy({"name": "No currency"})
        plain_category.with_company(self.company).valuation_currency_id = False
        self._receive(self.keyboard, 1200.0, 1000.0)
        self.mouse.categ_id = plain_category
        self._receive(self.mouse, 600.0, 0)

        order = self._order(self._create_kit("Plain", plain_category, self.keyboard + self.mouse))
        self._deliver(order)
        self._assert_cogs(self._invoice(order), -3600.0, -3600.0, currency=self.company_currency)

        order = self._order(self.kit)
        self._deliver(order)
        self._assert_cogs(self._invoice(order), -3600.0, -3.4)
