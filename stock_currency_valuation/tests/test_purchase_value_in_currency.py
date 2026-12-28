from freezegun import freeze_time
from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import TestStockCurrencyValuationCommon


@tagged("post_install", "-at_install")
class TestPurchaseValueInCurrency(TestStockCurrencyValuationCommon):
    """Value in currency of a purchase receipt without manual rate: from the bills when
    there are, from the order for the rest, like the core does in company currency."""

    def _receipt(self, qty, price_unit, date_str, currency=None, inverse_rate=0.0):
        with freeze_time(date_str):
            po = self.env["purchase.order"].create(
                {
                    "partner_id": self.vendor.id,
                    "currency_id": (currency or self.company_currency).id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "product_qty": qty,
                                "price_unit": price_unit,
                                "tax_ids": [Command.clear()],
                                "uom_id": self.uom_unit.id,
                                "date_planned": date_str,
                            }
                        )
                    ],
                }
            )
            po.button_confirm()
            picking = po.picking_ids
            if inverse_rate:
                picking.inverse_currency_rate = inverse_rate
            move = picking.move_ids
            move.quantity = qty
            move.picked = True
            picking.button_validate()
            return po, move

    def _bill(self, po, date_str, price_unit, qty=None, currency=None):
        with freeze_time(date_str):
            bill = self.env["account.move"].browse(po.action_create_invoice()["res_id"])
            bill.invoice_date = date_str
            if currency:
                bill.currency_id = currency
            line = bill.invoice_line_ids
            line.write({"price_unit": price_unit, "tax_ids": [Command.clear()]})
            if qty:
                line.quantity = qty
            bill.action_post()
            return bill

    def test_order_in_currency_not_billed(self):
        """Without a bill, the value in currency is the order's: 10 u at USD 100."""
        _po, move = self._receipt(10, 100.0, self.DAY_1, self.secondary_currency)
        self._assert_almost(move.value_in_currency, 1000.0)
        self._assert_almost(move.value, 1000000.0)

    def test_order_in_currency_billed_in_currency(self):
        """The bill in USD sets both amounts: USD 105 a unit, at the bill's rate."""
        po, move = self._receipt(10, 100.0, self.DAY_1, self.secondary_currency)
        self._bill(po, self.DAY_2, 105.0)
        self._assert_almost(move.value_in_currency, 1050.0)
        self._assert_almost(move.value, 1050.0 * self.INVERSE_D2)

    def test_order_in_currency_billed_in_company_currency(self):
        """A USD order billed in pesos keeps the order's USD and takes the bill's pesos:
        USD 1.000 and 1.300.000 pesos, so the dollar is at 1.300."""
        po, move = self._receipt(10, 100.0, self.DAY_1, self.secondary_currency)
        self._bill(po, self.DAY_2, 130000.0, currency=self.company_currency)
        self._assert_almost(move.value, 1300000.0)
        self._assert_almost(move.value_in_currency, 1000.0)

    def test_order_in_currency_partially_billed(self):
        """Billed quantity from the bill and the rest from the order: 4 u at USD 105 and 6 u
        at USD 100."""
        po, move = self._receipt(10, 100.0, self.DAY_1, self.secondary_currency)
        self._bill(po, self.DAY_2, 105.0, qty=4)
        self._assert_almost(move.value_in_currency, 1020.0)

    def test_order_in_company_currency_converts_at_the_bill_date(self):
        """A pesos order converts at the move date until the bill, and at the bill date
        after it."""
        po, move = self._receipt(10, 100000.0, self.DAY_1)
        self._assert_almost(move.value_in_currency, 1000000.0 / self.INVERSE_D1)
        self._bill(po, self.DAY_3, 100000.0)
        self._assert_almost(move.value, 1000000.0)
        self._assert_almost(move.value_in_currency, 1000000.0 / self.INVERSE_D3)

    def test_manual_rate_is_kept_when_the_bill_changes_the_value(self):
        """With a manual rate, the bill's new pesos convert at that rate."""
        po, move = self._receipt(10, 100000.0, self.DAY_1, inverse_rate=1100.0)
        self._bill(po, self.DAY_3, 110000.0)
        self._assert_almost(move.value, 1100000.0)
        self._assert_almost(move.value_in_currency, 1000.0)

    def test_order_in_currency_with_manual_rate_not_billed(self):
        """A USD order received with a manual rate, as in 18 (gl, 16/11 in #76658): the
        amount in currency is the order's and the pesos come from that rate, not from the
        rate of the date (day 3 is at 1.500). USD 1.000 at 1.000 is 1.000.000 pesos."""
        _po, move = self._receipt(10, 100.0, self.DAY_3, self.secondary_currency, inverse_rate=self.INVERSE_D1)
        self._assert_almost(move.value, 1000000.0)
        self._assert_almost(move.value_in_currency, 1000.0)
        self._assert_almost(self._product().standard_price_in_currency, 100.0)

    def test_order_in_currency_with_manual_rate_billed(self):
        """Once billed, the pesos are the bill's and the amount in currency stays the
        order's: the manual rate no longer applies (gl, 16/11 in #76658)."""
        po, move = self._receipt(10, 100.0, self.DAY_3, self.secondary_currency, inverse_rate=self.INVERSE_D1)
        self._bill(po, self.DAY_3, 100.0)
        self._assert_almost(move.value, 1000.0 * self.INVERSE_D3)
        self._assert_almost(move.value_in_currency, 1000.0)

    def test_order_in_currency_received_before_the_bill_of_an_earlier_date(self):
        """Received on day 2 (1.200) with the rate of day 1 typed on the receipt, billed
        with date of day 1: the amount in currency is the order's all along, and the pesos
        go from the receipt rate to the bill's (ticket 132361, ingadhoc/stock#1147)."""
        po, move = self._receipt(10, 10.0, self.DAY_2, self.secondary_currency, inverse_rate=self.INVERSE_D1)
        self._assert_almost(move.value, 100000.0)
        self._assert_almost(move.value_in_currency, 100.0)
        self._bill(po, self.DAY_1, 10.0)
        self._assert_almost(move.value, 100.0 * self.INVERSE_D1)
        self._assert_almost(move.value_in_currency, 100.0)

    def test_bill_posted_by_a_user_with_billing_only(self):
        """Without access to the recorded costs, on a product already delivered and with a
        cost typed before: 1200 a unit at the rate typed on the receipt."""
        with freeze_time("2023-12-31"):
            self._product().standard_price = 900.0
        picking, _receipt = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        _picking, delivery = self._delivery(2, self.DAY_2)
        user = new_test_user(
            self.env,
            login="scv_billing",
            groups="account.group_account_invoice",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )
        with freeze_time(self.DAY_3):
            bill = self.env["account.move"].browse(picking.purchase_id.action_create_invoice()["res_id"])
            bill.invoice_date = self.DAY_3
            bill.invoice_line_ids.write({"price_unit": 1200.0, "tax_ids": [Command.clear()]})
            self.env.flush_all()
            self.env.invalidate_all()
            bill.with_user(user).action_post()
        self.env.invalidate_all()
        self._assert_almost(delivery.value, -2400.0)
        self._assert_almost(delivery.value_in_currency, -2.4)
