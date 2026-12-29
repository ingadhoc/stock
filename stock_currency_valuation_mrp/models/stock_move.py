from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    # Twin of the core's ``price_unit`` for produced moves, set by ``mrp.production._cal_price``
    price_unit_in_currency = fields.Float(digits=0, copy=False)

    def _get_currency_price_unit(self, default=0.0):
        """A produced move updates the average cost in currency with its own price in currency."""
        self.ensure_one()
        if self.price_unit_in_currency:
            return self.price_unit_in_currency
        return super()._get_currency_price_unit(default=default)
