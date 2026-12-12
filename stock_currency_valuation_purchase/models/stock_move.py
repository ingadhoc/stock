from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _get_receipt_rate(self):
        """Manual rate of the receipt when the purchase is in the valuation currency, or 0.

        With it the company amount of a billed receipt is the bill price at this rate, instead
        of the core's conversion at the bill date. Before the bill, stock_currency_valuation
        already gives back the order amount in currency (_is_valued_from_foreign_quotation).
        """
        self.ensure_one()
        rate = self.picking_id.currency_rate
        if not rate or not self.purchase_line_id:
            return 0
        valuation_currency = self.with_company(self.company_id).valuation_currency_id
        if self.purchase_line_id.order_id.currency_id != valuation_currency:
            return 0
        return rate

    def _get_value_from_bill(self, aml):
        rate = self._get_receipt_rate()
        if rate and aml.currency_id == self.purchase_line_id.order_id.currency_id:
            return aml.company_id.currency_id.round(aml.price_subtotal / rate)
        return super()._get_value_from_bill(aml)
