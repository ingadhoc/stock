from odoo.tests import tagged

from .common import TestStockCurrencyValuationCommon


@tagged("post_install", "-at_install")
class TestReceiptAtZeroCost(TestStockCurrencyValuationCommon):
    """Goods received at zero (a warranty replacement, for instance) bring the unit cost
    down in both currencies."""

    def _receive_paid_and_free(self):
        self._purchase_receipt(10, 1000.0, self.INVERSE_D1, self.DAY_1)
        _picking, free_move = self._purchase_receipt(10, 0.0, self.INVERSE_D1, self.DAY_2)
        self._assert_almost(free_move.value, 0.0)
        self._assert_almost(free_move.value_in_currency, 0.0)
        self._assert_almost(self._product().standard_price, 500.0)
        self._assert_almost(self._product().standard_price_in_currency, 0.5)

    def test_average_cost(self):
        self._receive_paid_and_free()

        _picking, out_move = self._delivery(4, self.DAY_3)

        self._assert_almost(out_move.value, -2000.0)
        self._assert_almost(out_move.value_in_currency, -2.0)
        self._assert_almost(self._product().total_value_in_currency, 8.0)

    def test_fifo_cost(self):
        self.category.property_cost_method = "fifo"
        self._receive_paid_and_free()

        _picking, out_move = self._delivery(4, self.DAY_3)

        # The delivery takes the paid layer, not the unit cost.
        self._assert_almost(out_move.value, -4000.0)
        self._assert_almost(out_move.value_in_currency, -4.0)
