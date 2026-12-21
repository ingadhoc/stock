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
            value = aml.price_subtotal
            if aml.tax_ids:
                # Same as the core: non-deductible taxes (no account) are part of the cost
                value = aml.tax_ids.compute_all(
                    aml.price_unit * (1 - (aml.discount or 0.0) / 100.0),
                    currency=aml.currency_id,
                    quantity=aml.quantity,
                    product=aml.product_id,
                    partner=aml.partner_id,
                    rounding_method="round_globally",
                )["total_void"]
            return aml.company_id.currency_id.round(value / rate)
        return super()._get_value_from_bill(aml)
