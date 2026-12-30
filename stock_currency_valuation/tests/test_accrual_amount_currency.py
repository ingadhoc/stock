import unittest
from datetime import timedelta

from freezegun import freeze_time
from odoo import Command, fields
from odoo.tests import tagged

from .common import TestStockCurrencyValuationCommon


class AccrualAmountCurrencyCommon(TestStockCurrencyValuationCommon):
    """The stock valuation line of each accrual of the closing carries its amount in the
    valuation currency, and its reversal takes it back (PO decision in task 76658). The
    counterpart stays as the core builds it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.third_currency = cls.env["res.currency"].create({"name": "SC3", "symbol": "€", "rounding": 0.01})
        cls.env["res.currency.rate"].create(
            {
                "name": fields.Date.to_date(cls.DAY_1) - timedelta(days=1),
                "rate": 1 / 900.0,
                "currency_id": cls.third_currency.id,
                "company_id": cls.company.id,
            }
        )

    def _order(self, currency, price_unit, qty=10, product=None):
        with freeze_time(self.DAY_1):
            order = self.env["purchase.order"].create(
                {
                    "partner_id": self.vendor.id,
                    "currency_id": currency.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": (product or self.product).id,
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
        return order

    def _receive(self, order):
        with freeze_time(self.DAY_1):
            for move in order.picking_ids.move_ids:
                move.quantity = move.product_uom_qty
                move.picked = True
            order.picking_ids.button_validate()

    def _accrue(self):
        """Accrual entries at day 3, without their reversals."""
        with freeze_time(self.DAY_3):
            data = self.company._get_accrual_data(date=fields.Date.to_date(self.DAY_3))
        entries = self.env["account.move"].union(vals["move"] for vals in data.values())
        self.assertTrue(entries, "There is something to accrue")
        return entries.filtered(lambda entry: not entry.reversed_entry_id)

    def _stock_line(self, entries, product=None, display_type=None):
        line = entries.line_ids.filtered(
            lambda line: line.account_id == self.valuation_account
            and line.product_id == (product or self.product)
            and (not display_type or line.display_type == display_type)
        )
        self.assertEqual(len(line), 1)
        return line


@tagged("post_install", "-at_install")
class TestPurchaseAccrualAmountCurrency(AccrualAmountCurrencyCommon):
    def test_purchase_in_the_valuation_currency_keeps_the_core_amount(self):
        self._receive(self._order(self.secondary_currency, 100.0))

        line = self._stock_line(self._accrue())
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, 1000.0)

    def test_purchase_in_another_currency_converts_at_the_accrual_date(self):
        self._receive(self._order(self.third_currency, 100.0))

        entries = self._accrue()
        line = self._stock_line(entries)
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, line.balance / self.INVERSE_D3)
        counterpart = entries.line_ids.filtered(lambda line: line.currency_id == self.third_currency)
        self._assert_almost(sum(counterpart.mapped("amount_currency")), -1000.0)

    def test_purchase_billed_not_received(self):
        self.product.purchase_method = "purchase"
        order = self._order(self.secondary_currency, 100.0)
        with freeze_time(self.DAY_1):
            bill = self.env["account.move"].browse(order.action_create_invoice()["res_id"])
            bill.invoice_date = self.DAY_1
            bill.action_post()

        line = self._stock_line(self._accrue())
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, -1000.0)

    def test_reversal_takes_the_amount_in_currency_back(self):
        self._receive(self._order(self.company_currency, 100000.0))

        entries = self._accrue()
        line = self._stock_line(entries)
        self._assert_almost(line.amount_currency, line.balance / self.INVERSE_D3)
        reversal = self.env["account.move"].search([("reversed_entry_id", "in", entries.ids)])
        reversed_line = self._stock_line(reversal)
        self.assertEqual(reversed_line.currency_id, self.secondary_currency)
        self._assert_almost(reversed_line.amount_currency, -line.amount_currency)

    def test_account_shared_by_two_valuation_currencies(self):
        """The closing of such an account stays in company currency, and so do its accruals."""
        category = self.env["product.category"].create(
            {"name": "SCV other currency", "property_cost_method": "average", "property_valuation": "real_time"}
        )
        category.with_company(self.company).property_stock_valuation_account_id = self.valuation_account
        category.with_company(self.company).valuation_currency_id = self.third_currency
        other_product = self.env["product.product"].create(
            {"name": "Producto T", "is_storable": True, "categ_id": category.id, "uom_id": self.uom_unit.id}
        )
        self._receive(self._order(self.company_currency, 100000.0))
        self._receive(self._order(self.company_currency, 50000.0, product=other_product))

        entries = self._accrue()
        for product in self.product | other_product:
            line = self._stock_line(entries, product)
            self.assertEqual(line.currency_id, self.company_currency)
            self._assert_almost(line.amount_currency, line.balance)

    def test_shared_account_with_a_product_in_no_currency(self):
        category = self.env["product.category"].create(
            {"name": "SCV no currency", "property_cost_method": "average", "property_valuation": "real_time"}
        )
        category.with_company(self.company).property_stock_valuation_account_id = self.valuation_account
        plain_product = self.env["product.product"].create(
            {"name": "Producto sin moneda", "is_storable": True, "categ_id": category.id, "uom_id": self.uom_unit.id}
        )
        self._receive(self._order(self.company_currency, 100000.0))
        self._receive(self._order(self.company_currency, 50000.0, product=plain_product))

        entries = self._accrue()
        self.assertEqual(self._stock_line(entries).currency_id, self.secondary_currency)
        self.assertEqual(self._stock_line(entries, plain_product).currency_id, self.company_currency)


@tagged("post_install", "-at_install")
class TestSaleAccrualAmountCurrency(AccrualAmountCurrencyCommon):
    """Sale accruals: quantity times the cost in currency, as a delivery is valued."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "sale_id" not in cls.env["stock.picking"]._fields:
            raise unittest.SkipTest("sale_stock is not installed")

    def _sale_stock_line(self):
        # The receipt that brings the stock is not billed either, so it is accrued too:
        # the sale accrual books its lines as cogs.
        return self._stock_line(self._accrue(), display_type="cogs")

    def _sale(self, qty, deliver, currency=None):
        # 10 on hand at USD 1 each (1000 at 1000).
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        customer = self.env["res.partner"].create({"name": "SCV Accrual Customer"})
        with freeze_time(self.DAY_2):
            order = self.env["sale.order"].create(
                {
                    "partner_id": customer.id,
                    "pricelist_id": self.env["product.pricelist"]
                    .create({"name": "SCV", "currency_id": (currency or self.company_currency).id})
                    .id,
                    "order_line": [
                        Command.create({"product_id": self.product.id, "product_uom_qty": qty, "price_unit": 50.0})
                    ],
                }
            )
            order.action_confirm()
            if deliver:
                move = order.picking_ids.move_ids
                move.quantity = qty
                move.picked = True
                order.picking_ids.button_validate()
            else:
                order._create_invoices().action_post()
        return order

    def test_delivered_not_invoiced(self):
        self._sale(4, deliver=True)

        line = self._sale_stock_line()
        self._assert_almost(line.balance, -4000.0)
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, -4.0)

    def test_delivered_not_invoiced_in_the_valuation_currency(self):
        """The core brings the order currency with a zero amount."""
        order = self._sale(4, deliver=True, currency=self.secondary_currency)
        self.assertEqual(order.currency_id, self.secondary_currency)

        line = self._sale_stock_line()
        self._assert_almost(line.balance, -4000.0)
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, -4.0)

    def test_invoiced_not_delivered(self):
        self.product.invoice_policy = "order"
        self._sale(4, deliver=False)

        line = self._sale_stock_line()
        self.assertGreater(line.balance, 0)
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, 4.0)

    def _set_cost(self, cost, cost_in_currency):
        product = self.product.with_company(self.company).with_context(disable_auto_revaluation=True)
        product.write({"standard_price": cost, "standard_price_in_currency": cost_in_currency})

    def test_negative_cost(self):
        self._sale(4, deliver=True)
        self._set_cost(-1000.0, -1.0)

        line = self._sale_stock_line()
        self._assert_almost(line.balance, 4000.0)
        self.assertEqual(line.currency_id, self.secondary_currency)
        self._assert_almost(line.amount_currency, 4.0)

    def test_cost_negative_only_in_currency(self):
        """No line can carry both: the accrual stays in company currency."""
        self._sale(4, deliver=True)
        self._set_cost(1000.0, -1.0)

        line = self._sale_stock_line()
        self._assert_almost(line.balance, -4000.0)
        self.assertEqual(line.currency_id, self.company_currency)

    def test_valued_in_the_company_currency(self):
        self._sale(4, deliver=True)
        self.category.with_company(self.company).valuation_currency_id = self.company_currency
        self._set_cost(1000.0, 900.0)

        line = self._sale_stock_line()
        self.assertEqual(line.currency_id, self.company_currency)
        self._assert_almost(line.amount_currency, line.balance)
