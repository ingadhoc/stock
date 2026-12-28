from collections import defaultdict

from freezegun import freeze_time
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestStockCurrencyValuationCommon


@tagged("post_install", "-at_install")
class TestClosingAmountCurrency(TestStockCurrencyValuationCommon):
    """The periodic closing entry carries the secondary amount, and keeps balancing per
    currency after the entry is split into one line per product."""

    def setUp(self):
        super().setUp()
        self.category.with_company(self.company).property_valuation = "periodic"

    def _assert_balanced_per_currency(self, entry):
        self._assert_almost(sum(entry.line_ids.mapped("balance")), 0.0)
        by_currency = defaultdict(float)
        for line in entry.line_ids:
            by_currency[line.currency_id] += line.amount_currency
        for currency, total in by_currency.items():
            self._assert_almost(total, 0.0, msg=f"The entry does not balance in {currency.name}")

    def _close(self):
        self.company.action_close_stock_valuation()
        closings = self.env["account.move"].search([("company_id", "=", self.company.id)], order="id desc", limit=1)
        return closings

    def test_closing_entry_carries_the_secondary_amount(self):
        self._purchase_receipt(4, 25000.0, self.INVERSE_D1, self.DAY_1)
        entry = self._close()

        self.assertTrue(entry, "The closing has to produce an entry.")
        in_secondary = entry.line_ids.filtered(lambda line: line.currency_id == self.secondary_currency)
        self.assertTrue(in_secondary, "The valuation lines have to be in the secondary currency.")
        self.assertTrue(all(line.amount_currency for line in in_secondary))

    def test_closing_entry_balances_per_currency(self):
        self._purchase_receipt(4, 25000.0, self.INVERSE_D1, self.DAY_1)
        entry = self._close()
        self._assert_balanced_per_currency(entry)

    def test_split_per_product_keeps_the_secondary_balance(self):
        """The entry is split into one line per product, so the secondary amount has to be
        PRORATED and not copied. Copying it would leave each product line carrying the full
        amount: the entry would still add up in company currency and not in the other one,
        which is exactly the failure this asserts against."""
        self._purchase_receipt(4, 25000.0, self.INVERSE_D1, self.DAY_1)
        second_product = self.env["product.product"].create(
            {
                "name": "Segundo producto",
                "is_storable": True,
                "categ_id": self.category.id,
                "uom_id": self.uom_unit.id,
            }
        )
        # It needs a cost, in both currencies: a product worth zero contributes no delta,
        # the split produces a SINGLE product line, and then prorating or copying the
        # secondary amount give the same result — the scenario would not exercise the
        # proration at all.
        scoped = second_product.with_company(self.company)
        scoped.standard_price = 25000.0
        scoped.standard_price_in_currency = 25.0
        # Same category, so the same valuation account: the closing line for that account
        # gets split between the two products.
        quant = (
            self.env["stock.quant"]
            .with_context(inventory_mode=True)
            .create(
                {
                    "product_id": second_product.id,
                    "location_id": self.stock_location.id,
                    "inventory_quantity": 3.0,
                }
            )
        )
        quant.action_apply_inventory()

        entry = self._close()

        self._assert_balanced_per_currency(entry)
        # The split really happened over MORE THAN ONE product, otherwise there is nothing
        # to prorate and this test measures nothing. Only the valuation leg is split —the
        # counterpart stays whole— so with N product lines an amount copied instead of
        # prorated would leave N x amount against a single -amount.
        valuation_lines = entry.line_ids.filtered(
            lambda line: line.currency_id == self.secondary_currency and line.product_id
        )
        self.assertGreater(
            len(valuation_lines),
            1,
            "The closing has to split over several products for the proration to be exercised.",
        )

    def _plain_product_on_the_same_account(self, standard_price=3333.0, qty=3.0):
        plain_category = self.env["product.category"].create(
            {"name": "Plain, no valuation currency", "property_cost_method": "average"}
        )
        plain_category.with_company(self.company).property_valuation = "periodic"
        # Same valuation account as the fixture's category, and no secondary currency.
        plain_category.with_company(self.company).property_stock_valuation_account_id = self.valuation_account
        plain = self.env["product.product"].create(
            {
                "name": "Producto sin moneda",
                "is_storable": True,
                "categ_id": plain_category.id,
                "uom_id": self.uom_unit.id,
            }
        )
        plain.with_company(self.company).standard_price = standard_price
        quant = (
            self.env["stock.quant"]
            .with_context(inventory_mode=True)
            .create({"product_id": plain.id, "location_id": self.stock_location.id, "inventory_quantity": qty})
        )
        quant.action_apply_inventory()
        self.assertFalse(plain.with_company(self.company).valuation_currency_id)
        return plain

    def test_account_shared_with_products_in_no_currency(self):
        """A valuation account holding products valued in a second currency AND products
        valued in none: the line of each product valued in the currency carries its own
        amount in it, and the others stay in company currency (PO decision, task 76658).

        Sharing the account's amount out by the company-currency balances instead gave it
        to products it does not belong to: measured on a database with demo data, of 100
        belonging to a single product that product kept 14,49.
        """
        self._purchase_receipt(4, 25000.0, self.INVERSE_D1, self.DAY_1)
        plain = self._plain_product_on_the_same_account()

        entry = self._close()

        product_line = entry.line_ids.filtered(lambda line: line.product_id == self.product)
        self.assertEqual(product_line.currency_id, self.secondary_currency)
        self._assert_almost(product_line.amount_currency, 100.0)
        plain_line = entry.line_ids.filtered(lambda line: line.product_id == plain)
        self.assertEqual(plain_line.currency_id, self.company_currency)
        self._assert_almost(plain_line.amount_currency, plain_line.balance)
        # Balanced in company currency and in the secondary one. Not per company currency
        # line: the counterpart is in the secondary currency and also holds the plain
        # product's amount.
        self._assert_almost(sum(entry.line_ids.mapped("balance")), 0.0)
        in_secondary = entry.line_ids.filtered(lambda line: line.currency_id == self.secondary_currency)
        self._assert_almost(sum(in_secondary.mapped("amount_currency")), 0.0)

    def test_account_shared_with_a_product_going_the_other_way(self):
        """On a shared account, the product valued in no currency moves the account the
        other way: the closing does not fail on the sign of the counterpart, which stays in
        company currency, and the product line keeps its own amount in currency."""
        self._purchase_receipt(4, 25000.0, self.INVERSE_D1, self.DAY_1)
        plain = self._plain_product_on_the_same_account()
        # First closing, posted: both products are booked.
        self._close().action_post()
        # The plain product leaves the stock, for more than the other one comes in.
        quant = self.env["stock.quant"].search(
            [("product_id", "=", plain.id), ("location_id", "=", self.stock_location.id)]
        )
        quant.with_context(inventory_mode=True).inventory_quantity = 0.0
        quant.action_apply_inventory()
        self._purchase_receipt(1, 2000.0, self.INVERSE_D1, self.DAY_2)

        entry = self._close()

        product_line = entry.line_ids.filtered(lambda line: line.product_id == self.product)
        self.assertEqual(product_line.currency_id, self.secondary_currency)
        self._assert_almost(product_line.amount_currency, 2.0)
        counterparts = entry.line_ids.filtered(lambda line: line.account_id != self.valuation_account)
        in_secondary = counterparts.filtered(lambda line: line.currency_id == self.secondary_currency)
        counterpart = counterparts - in_secondary
        self.assertGreater(counterpart.balance, 0.0, "The account goes down, so its counterpart goes up.")
        self.assertEqual(counterpart.currency_id, self.company_currency)
        # The amount in currency goes on its own line, with no balance.
        self._assert_almost(in_secondary.balance, 0.0)
        self._assert_almost(in_secondary.amount_currency, -2.0)
        self._assert_almost(sum(entry.line_ids.mapped("balance")), 0.0)

    def _booked(self):
        lines = self.env["account.move.line"].search(
            [("account_id", "=", self.valuation_account.id), ("parent_state", "=", "posted")]
        )
        in_secondary = lines.filtered(lambda line: line.currency_id == self.secondary_currency)
        return sum(lines.mapped("balance")), sum(in_secondary.mapped("amount_currency"))

    def test_amount_in_currency_with_the_balance_already_right(self):
        """A purchase billed in company currency books the company amount only: the closing
        completes the amount in currency although there is no balance to book."""
        # Leaves nothing else to book: the next closing has no company amount at all.
        self._purchase_receipt(1, 1000.0, self.INVERSE_D1, self.DAY_1)
        self._close().action_post()
        self.category.with_company(self.company).property_valuation = "real_time"
        picking, _move = self._purchase_receipt(10, 1000.0, 0, self.DAY_1)
        with freeze_time(self.DAY_1):
            bill = self.env["account.move"].browse(picking.purchase_id.action_create_invoice()["res_id"])
            bill.invoice_date = self.DAY_1
            bill.invoice_line_ids.tax_ids = False
            bill.action_post()
        self.assertEqual(self._booked(), (11000.0, 1.0))

        entry = self._close()
        entry.action_post()

        self._assert_balanced_per_currency(entry)
        self.assertFalse(any(entry.line_ids.mapped("balance")))
        product_line = entry.line_ids.filtered(lambda line: line.product_id == self.product)
        self._assert_almost(product_line.amount_currency, 10.0)
        self._assert_almost(self._booked()[0], 11000.0)
        self._assert_almost(self._booked()[1], self._product().total_value_in_currency)
        with self.assertRaises(UserError):
            self.company.action_close_stock_valuation()

    def test_currencies_going_opposite_ways(self):
        """Up in company currency and down in the other one: the line cannot carry both,
        so the amount in currency goes on its own line."""
        _picking, move = self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        self._close().action_post()
        self.env["product.value"].create(
            {"move_id": move.id, "value": 12000, "value_in_currency": 9.0, "company_id": self.company.id}
        )
        entry = self._close()
        entry.action_post()
        in_secondary = entry.line_ids.filtered(lambda line: line.currency_id == self.secondary_currency)
        self._assert_almost(sum(in_secondary.mapped("amount_currency")), 0.0)
        self._assert_almost(self._booked()[0], 12000.0)
        self._assert_almost(self._booked()[1], 9.0)

    def test_each_product_takes_its_own_secondary_value(self):
        """Two products on the same account, received at different rates: each product
        line carries its own value in the secondary currency, not a share of the account's
        amount prorated by the company-currency balances (100 and 100 here, where the
        proration gave 86,96 and 113,04) (ingadhoc/stock#1087)."""
        self._purchase_receipt(4, 25000.0, self.INVERSE_D1, self.DAY_1)
        first_product = self.product
        second_product = self.env["product.product"].create(
            {
                "name": "Producto Q",
                "is_storable": True,
                "categ_id": self.category.id,
                "uom_id": self.uom_unit.id,
            }
        )
        self.product = second_product
        self._purchase_receipt(10, 13000.0, 1300.0, self.DAY_1)
        self.product = first_product

        entry = self._close()

        self._assert_balanced_per_currency(entry)
        for product in first_product | second_product:
            line = entry.line_ids.filtered(lambda line, product=product: line.product_id == product)
            self.assertEqual(len(line), 1)
            self._assert_almost(line.amount_currency, 100.0, msg=f"Secondary amount of {product.name}")

    def test_secondary_shares_add_up_to_the_cent(self):
        """Three equal shares of 100 round to 33,33 each and a cent goes missing. The
        leftover has to land on one of the lines: the entry balances in company currency
        either way, so nothing downstream would catch it and it would post unbalanced in
        the secondary currency."""
        vals = {
            "account_id": self.valuation_account.id,
            "name": "Closing",
            "debit": 300.0,
            "credit": 0.0,
            "product_id": False,
            "currency_id": self.secondary_currency.id,
            "amount_currency": 100.0,
        }
        product_vals = [self.company._get_valuation_val(vals, 100.0, False, net=300.0) for _ in range(3)]

        balanced = self.company._balance_valuation_extra_vals(vals, product_vals)

        self._assert_almost(sum(share["amount_currency"] for share in balanced), 100.0)
        for share in balanced:
            self.assertEqual(
                share["amount_currency"],
                self.secondary_currency.round(share["amount_currency"]),
                "Every share is rounded to the currency precision.",
            )
