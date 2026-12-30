from freezegun import freeze_time
from odoo import Command
from odoo.tests import tagged

from .common import TestStockCurrencyValuationCommon


@tagged("post_install", "-at_install")
class TestEntryAmountCurrency(TestStockCurrencyValuationCommon):
    """The entries booked per flow carry the amount in the valuation currency on their
    stock valuation line, as in 18: moves to or from a location with its own valuation
    account, and landed costs (PO decision in task 76658)."""

    def _stock_valuation_line(self, entry):
        line = entry.line_ids.filtered(lambda line: line.account_id == self.valuation_account)
        self.assertEqual(len(line), 1)
        return line

    def test_move_to_a_location_with_its_own_account(self):
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        expense_account = self.env["account.account"].create(
            {"name": "SCV Scrap expense", "code": "SCVEXP", "account_type": "expense"}
        )
        scrap_location = self.env["stock.location"].create(
            {
                "name": "SCV Scrap",
                "usage": "inventory",
                "valuation_account_id": expense_account.id,
                "company_id": self.company.id,
            }
        )
        with freeze_time(self.DAY_2):
            picking = self.env["stock.picking"].create(
                {
                    "picking_type_id": self.warehouse.int_type_id.id,
                    "location_id": self.stock_location.id,
                    "location_dest_id": scrap_location.id,
                    "move_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "product_uom_qty": 4,
                                "uom_id": self.uom_unit.id,
                                "location_id": self.stock_location.id,
                                "location_dest_id": scrap_location.id,
                            }
                        )
                    ],
                }
            )
            picking.action_confirm()
            picking.action_assign()
            move = picking.move_ids
            move.quantity = 4
            move.picked = True
            picking.button_validate()
            self.assertEqual(picking.state, "done")

        self._assert_almost(move.value_in_currency, -4.0)
        self.assertTrue(move.account_move_id)
        stock_line = self._stock_valuation_line(move.account_move_id)
        self._assert_almost(stock_line.balance, move.value)
        self.assertEqual(stock_line.currency_id, self.secondary_currency)
        self._assert_almost(stock_line.amount_currency, -4.0)
        expense_line = move.account_move_id.line_ids.filtered(lambda line: line.account_id == expense_account)
        self.assertEqual(expense_line.currency_id, self.company_currency)

    def test_landed_cost_entry(self):
        picking, move = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        lc = self._landed_cost(picking=picking, amount=200, inverse_rate=self.INVERSE_D2, date_str=self.DAY_2)

        self.assertTrue(lc.account_move_id)
        stock_line = self._stock_valuation_line(lc.account_move_id)
        self._assert_almost(stock_line.balance, 200.0)
        self.assertEqual(stock_line.currency_id, self.secondary_currency)
        self._assert_almost(stock_line.amount_currency, 0.17)
        self._assert_almost(move.value_in_currency, 10.17)

    def test_landed_cost_entry_of_a_product_in_no_currency(self):
        plain_category = self.env["product.category"].create(
            {
                "name": "Plain, no valuation currency",
                "property_cost_method": "average",
                "property_valuation": "real_time",
            }
        )
        plain_category.with_company(self.company).property_stock_valuation_account_id = self.valuation_account
        self.product = self.env["product.product"].create(
            {"name": "Producto N", "is_storable": True, "categ_id": plain_category.id, "uom_id": self.uom_unit.id}
        )
        picking, _move = self._purchase_receipt(10, 1000.0, 0, self.DAY_1)
        lc = self._landed_cost(picking=picking, amount=200, inverse_rate=self.INVERSE_D2, date_str=self.DAY_2)

        stock_line = self._stock_valuation_line(lc.account_move_id)
        self.assertEqual(stock_line.currency_id, self.company_currency)
