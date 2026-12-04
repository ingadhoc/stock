from freezegun import freeze_time
from odoo import Command
from odoo.tests import tagged

from .common import TestStockCurrencyValuationCommon


@tagged("post_install", "-at_install")
class TestPriceDifferenceInCurrency(TestStockCurrencyValuationCommon):
    """A bill of a standard cost product at another price: its price difference takes the
    difference in currency off the stock valuation account too, so the account holds the
    standard cost in currency, as the inventory does (PO decision in task 76658)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.anglo_saxon_accounting = True
        cls.price_difference_account = cls.env["account.account"].create(
            {"name": "SCV Price Difference", "code": "SCVPDIFF", "account_type": "expense"}
        )
        category = cls.category.with_company(cls.company)
        category.property_cost_method = "standard"
        category.property_price_difference_account_id = cls.price_difference_account
        product = cls.product.with_company(cls.company)
        product.standard_price = 100000.0
        product.standard_price_in_currency = 100.0

    def _billed_receipt(self, price_unit, currency, qty=10):
        with freeze_time(self.DAY_1):
            order = self.env["purchase.order"].create(
                {
                    "partner_id": self.vendor.id,
                    "currency_id": currency.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "product_qty": qty,
                                "price_unit": price_unit,
                                "tax_ids": [Command.clear()],
                                "uom_id": self.uom_unit.id,
                                "date_planned": self.DAY_1,
                            }
                        )
                    ],
                }
            )
            order.button_confirm()
            move = order.picking_ids.move_ids
            move.quantity = qty
            move.picked = True
            order.picking_ids.button_validate()
            bill = self.env["account.move"].browse(order.action_create_invoice()["res_id"])
            bill.invoice_date = self.DAY_1
            bill.action_post()
        return bill

    def _lines(self, bill, account):
        return bill.line_ids.filtered(lambda line: line.account_id == account)

    def test_bill_in_currency_takes_the_difference_off_in_currency(self):
        # 10 at USD 110 against a standard cost of USD 100 (100000 at 1000).
        bill = self._billed_receipt(110.0, self.secondary_currency)

        stock_lines = self._lines(bill, self.valuation_account)
        pdiff_on_stock = stock_lines.filtered(lambda line: line.display_type == "cogs")
        self._assert_almost(pdiff_on_stock.balance, -100000.0)
        self.assertEqual(pdiff_on_stock.currency_id, self.secondary_currency)
        self._assert_almost(pdiff_on_stock.amount_currency, -100.0)
        # The stock account holds the standard cost in both currencies.
        self._assert_almost(sum(stock_lines.mapped("balance")), 1000000.0)
        self._assert_almost(sum(stock_lines.mapped("amount_currency")), 1000.0)
        self._assert_almost(self._product().total_value_in_currency, 1000.0)

        # The price difference line stays as the core builds it.
        pdiff_line = self._lines(bill, self.price_difference_account)
        self._assert_almost(pdiff_line.balance, 100000.0)
        self.assertEqual(pdiff_line.currency_id, self.company_currency)

    def test_bill_in_company_currency_is_left_as_the_core_books_it(self):
        bill = self._billed_receipt(110000.0, self.company_currency)

        pdiff_on_stock = self._lines(bill, self.valuation_account).filtered(lambda line: line.display_type == "cogs")
        self._assert_almost(pdiff_on_stock.balance, -100000.0)
        self.assertEqual(pdiff_on_stock.currency_id, self.company_currency)
