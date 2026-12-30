import unittest

from freezegun import freeze_time
from odoo import Command, fields
from odoo.tests import tagged

from .common import TestStockCurrencyValuationCommon


@tagged("post_install", "-at_install")
class TestCogsAmountCurrency(TestStockCurrencyValuationCommon):
    """The cost of goods sold of the customer invoice takes the amount in currency of the
    delivery off the stock valuation account; the expense stays in company currency."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "sale_id" not in cls.env["stock.picking"]._fields:
            raise unittest.SkipTest("sale_stock is not installed")
        cls.product.invoice_policy = "order"

    def _order(self, qty=4, currency=None):
        with freeze_time(self.DAY_2):
            order = self.env["sale.order"].create(
                {
                    "partner_id": self.customer.id,
                    "pricelist_id": self.env["product.pricelist"]
                    .create({"name": "SCV", "currency_id": (currency or self.company_currency).id})
                    .id,
                    "order_line": [
                        Command.create({"product_id": self.product.id, "product_uom_qty": qty, "price_unit": 50.0})
                    ],
                }
            )
            order.action_confirm()
        return order

    def _deliver(self, order):
        with freeze_time(self.DAY_2):
            move = order.picking_ids.move_ids
            move.quantity = move.product_uom_qty
            move.picked = True
            order.picking_ids.button_validate()
        return move

    def _invoice(self, order):
        with freeze_time(self.DAY_3):
            invoice = order._create_invoices()
            invoice.invoice_date = self.DAY_3
            invoice.action_post()
        return invoice

    def _assert_cogs(self, invoice, balance, amount_currency):
        cogs_lines = invoice.line_ids.filtered(lambda line: line.display_type == "cogs")
        stock_line = cogs_lines.filtered(lambda line: line.account_id == self.valuation_account)
        self._assert_almost(stock_line.balance, balance)
        self.assertEqual(stock_line.currency_id, self.secondary_currency)
        self._assert_almost(stock_line.amount_currency, amount_currency)
        expense_line = cogs_lines - stock_line
        self._assert_almost(expense_line.balance, -balance)
        self.assertEqual(expense_line.currency_id, self.company_currency)

    def test_invoice_after_the_delivery(self):
        for currency in (self.company_currency, self.secondary_currency):
            with self.subTest(currency=currency.name):
                self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
                order = self._order(currency=currency)
                move = self._deliver(order)
                invoice = self._invoice(order)
                self._assert_cogs(invoice, move.value, move.value_in_currency)
                self._assert_cogs(invoice, -4000.0, -4.0)

    def test_invoice_before_the_delivery(self):
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        order = self._order()
        invoice = self._invoice(order)
        self._assert_cogs(invoice, -4000.0, -4.0)
        self._deliver(order)
        self._assert_cogs(invoice, -4000.0, -4.0)

    def test_invoice_while_the_product_has_no_cost(self):
        """Invoiced with no cost there is no cost of goods sold: the delivery creates it."""
        order = self._order()
        invoice = self._invoice(order)
        self.assertFalse(invoice.line_ids.filtered(lambda line: line.display_type == "cogs"))
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        self._deliver(order)
        self._assert_cogs(invoice, -4000.0, -4.0)

    def test_fifo_takes_the_layers_of_the_delivery(self):
        self.category.with_company(self.company).property_cost_method = "fifo"
        self._purchase_receipt(2, 1000.0, self.INVERSE_D1, self.DAY_1)
        self._purchase_receipt(10, 2400.0, self.INVERSE_D2, self.DAY_1)
        order = self._order()
        invoice = self._invoice(order)
        # 2 at USD 1 and 2 at USD 2.
        self._assert_cogs(invoice, -6800.0, -6.0)
        self._deliver(order)
        self._assert_cogs(invoice, -6800.0, -6.0)

    def test_correction_follows_each_currency(self):
        _picking, receipt = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        order = self._order()
        self._deliver(order)
        invoice = self._invoice(order)
        self.env["product.value"].create({"move_id": receipt.id, "value": 15000, "company_id": self.company.id})
        self._assert_cogs(invoice, -6000.0, -4.0)
        self.env["product.value"].create(
            {"move_id": receipt.id, "value": 15000, "value_in_currency": 20.0, "company_id": self.company.id}
        )
        self._assert_cogs(invoice, -6000.0, -8.0)

    def test_correction_in_a_locked_period(self):
        _picking, receipt = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        order = self._order()
        self._deliver(order)
        invoice = self._invoice(order)
        self.company.sudo().fiscalyear_lock_date = fields.Date.to_date(self.DAY_3)
        self._adjust(receipt, 15000, 20.0)
        self._assert_cogs(invoice, -4000.0, -4.0)
        correction = self.env["account.move.line"].search(
            [
                ("cogs_origin_id", "in", invoice.invoice_line_ids.ids),
                ("account_id", "=", self.valuation_account.id),
                ("move_id", "!=", invoice.id),
            ]
        )
        self._assert_almost(correction.balance, -2000.0)
        self._assert_almost(correction.amount_currency, -4.0)

    def _adjust(self, move, value, value_in_currency):
        self.env["product.value"].create(
            {
                "move_id": move.id,
                "value": value,
                "value_in_currency": value_in_currency,
                "company_id": self.company.id,
            }
        )

    def test_credit_note_brings_the_amount_back(self):
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        order = self._order()
        self._deliver(order)
        invoice = self._invoice(order)
        refund = invoice._reverse_moves([{"invoice_date": self.DAY_3}])
        refund.action_post()
        self._assert_cogs(refund, 4000.0, 4.0)

    def test_account_shared_by_two_valuation_currencies(self):
        """The closing of such an account stays in company currency, and so does the cost."""
        other_currency = self.env["res.currency"].create({"name": "SC3", "symbol": "€", "rounding": 0.01})
        category = self.env["product.category"].create(
            {"name": "SCV other currency", "property_cost_method": "average", "property_valuation": "real_time"}
        )
        category.with_company(self.company).property_stock_valuation_account_id = self.valuation_account
        category.with_company(self.company).valuation_currency_id = other_currency
        self.env["product.product"].create(
            {"name": "Producto T", "is_storable": True, "categ_id": category.id, "uom_id": self.uom_unit.id}
        )
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        order = self._order()
        self._deliver(order)
        invoice = self._invoice(order)
        stock_line = invoice.line_ids.filtered(lambda line: line.account_id == self.valuation_account)
        self.assertEqual(stock_line.currency_id, self.company_currency)
        self._assert_almost(stock_line.amount_currency, stock_line.balance)
