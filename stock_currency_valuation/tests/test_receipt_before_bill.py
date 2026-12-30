from freezegun import freeze_time
from odoo import Command

from .common import TestStockCurrencyValuationCommon


class TestReceiptBeforeBill(TestStockCurrencyValuationCommon):
    """A receipt validated before its vendor bill, of an order in a third currency.

    An order in the valuation currency is covered in test_purchase_value_in_currency.
    """

    def _foreign_order_receipt(self, qty, price_unit, inverse_rate, date_str, currency=None):
        with freeze_time(date_str):
            order = self.env["purchase.order"].create(
                {
                    "partner_id": self.vendor.id,
                    "currency_id": (currency or self.secondary_currency).id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "product_qty": qty,
                                "price_unit": price_unit,
                                "uom_id": self.uom_unit.id,
                                "date_planned": date_str,
                            }
                        )
                    ],
                }
            )
            order.button_confirm()
            picking = order.picking_ids
            picking.inverse_currency_rate = inverse_rate
            move = picking.move_ids
            move.quantity = qty
            move.picked = True
            picking.button_validate()
            self.assertEqual(picking.state, "done")
            return order, move

    def test_receipt_before_bill_order_in_third_currency_keeps_receipt_rate(self):
        """An order in a currency other than the valuation one converts its company value
        with the rate typed on the receipt."""
        third_currency = self.env["res.currency"].create({"name": "SC3", "symbol": "€", "rounding": 0.01})
        self.env["res.currency.rate"].create(
            {
                "name": self.DAY_2,
                "rate": 1 / 1250.0,
                "currency_id": third_currency.id,
                "company_id": self.company.id,
            }
        )
        # Order for 100 in the third currency (125000 in company currency on day 2), with the
        # rate of day 1 (1000) typed on the receipt.
        _order, move = self._foreign_order_receipt(
            qty=10, price_unit=10, inverse_rate=self.INVERSE_D1, date_str=self.DAY_2, currency=third_currency
        )
        self.assertAlmostEqual(move.value, 125000, places=2)
        self.assertAlmostEqual(move.value_in_currency, 125.00, places=2)
