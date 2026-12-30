from datetime import timedelta

from .common import TestStockCurrencyValuationCommon


class TestCorrectionInCurrency(TestStockCurrencyValuationCommon):
    """In 20 a change on a past receipt replays the later outgoing moves: their amount in
    currency has to follow, or both currencies stop telling the same story."""

    def _seed(self, cost_method):
        self.category.with_company(self.company).property_cost_method = cost_method
        if cost_method == "standard":
            product = self._product()
            product.standard_price = 1000
            product.standard_price_in_currency = 1.0
        _picking, receipt = self._purchase_receipt(10, 1000, self.INVERSE_D1, self.DAY_1)
        _delivery, delivery_move = self._delivery(qty=4, date_str=self.DAY_1)
        self.assertAlmostEqual(delivery_move.value, -4000, places=2)
        self.assertAlmostEqual(delivery_move.value_in_currency, -4.0, places=2)
        return receipt, delivery_move

    def _adjust(self, receipt, value, value_in_currency):
        self.env["product.value"].create(
            {
                "move_id": receipt.id,
                "value": value,
                "value_in_currency": value_in_currency,
                "company_id": self.company.id,
            }
        )

    def test_average_replays_the_outgoing_move(self):
        receipt, delivery_move = self._seed("average")
        self._adjust(receipt, 20000, 20.0)
        self.assertAlmostEqual(delivery_move.value, -8000, places=2)
        self.assertAlmostEqual(delivery_move.value_in_currency, -8.0, places=2)
        product = self._product()
        self.assertAlmostEqual(product.standard_price_in_currency, 2.0, places=2)
        self.assertAlmostEqual(product.total_value_in_currency, 12.0, places=2)

    def test_fifo_replays_the_outgoing_move(self):
        receipt, delivery_move = self._seed("fifo")
        self._adjust(receipt, 20000, 20.0)
        self.assertAlmostEqual(delivery_move.value, -8000, places=2)
        self.assertAlmostEqual(delivery_move.value_in_currency, -8.0, places=2)
        self.assertAlmostEqual(self._product().total_value_in_currency, 12.0, places=2)

    def _seed_two_fifo_layers(self):
        """10 at USD 1 and 10 at USD 2 (1200 each), 15 delivered: -22.000 and USD -20."""
        self.category.with_company(self.company).property_cost_method = "fifo"
        _picking, first = self._purchase_receipt(10, 1000, self.INVERSE_D1, self.DAY_1)
        _picking, second = self._purchase_receipt(10, 2400, self.INVERSE_D2, self.DAY_2)
        _delivery, delivery_move = self._delivery(qty=15, date_str=self.DAY_3)
        self._assert_almost(delivery_move.value, -22000)
        self._assert_almost(delivery_move.value_in_currency, -20.0)
        return first, second, delivery_move

    def _assert_moves_add_up_to_the_inventory(self, moves):
        product = self._product()
        product.invalidate_recordset(["total_value_in_currency"])
        self._assert_almost(sum(moves.mapped("value_in_currency")), product.total_value_in_currency)

    def test_fifo_correction_in_company_currency_leaves_the_other_one(self):
        first, second, delivery_move = self._seed_two_fifo_layers()
        self.env["product.value"].create({"move_id": first.id, "value": 15000, "company_id": self.company.id})
        self._assert_almost(delivery_move.value, -27000)
        self._assert_almost(delivery_move.value_in_currency, -20.0)
        self._assert_moves_add_up_to_the_inventory(first | second | delivery_move)

    def test_fifo_correction_in_currency_leaves_the_company_one(self):
        first, second, delivery_move = self._seed_two_fifo_layers()
        self._adjust(first, first.value, 15.0)
        self._assert_almost(delivery_move.value, -22000)
        self._assert_almost(delivery_move.value_in_currency, -25.0)
        self._assert_moves_add_up_to_the_inventory(first | second | delivery_move)

    def test_fifo_delivery_without_stock_takes_the_price_of_the_next_receipt(self):
        self.category.with_company(self.company).property_cost_method = "fifo"
        _picking, first = self._purchase_receipt(10, 1000, self.INVERSE_D1, self.DAY_1)
        _delivery, delivery_move = self._delivery(qty=15, date_str=self.DAY_2)
        self._assert_almost(delivery_move.value_in_currency, -15.0)
        _picking, second = self._purchase_receipt(10, 3000, self.INVERSE_D3, self.DAY_3)
        # 10 at USD 1 and the 5 that were missing at USD 2.
        self._assert_almost(delivery_move.value, -25000)
        self._assert_almost(delivery_move.value_in_currency, -20.0)
        self._assert_moves_add_up_to_the_inventory(first | second | delivery_move)

    def test_standard_reads_the_cost_in_force_at_the_move_date(self):
        _receipt, delivery_move = self._seed("standard")
        product = self._product()
        self.env["product.value"].create(
            {
                "product_id": product.id,
                "value": 3000,
                "value_in_currency": 3.0,
                "date": delivery_move.date - timedelta(seconds=1),
                "company_id": self.company.id,
            }
        )
        product._correct_inventory_valuation(delivery_move.date - timedelta(days=1))
        self.assertAlmostEqual(delivery_move.value, -12000, places=2)
        self.assertAlmostEqual(delivery_move.value_in_currency, -12.0, places=2)
