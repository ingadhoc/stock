from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    # Twin of the core's ``price_unit`` for produced moves, set by ``mrp.production._cal_price``
    price_unit_in_currency = fields.Float(digits=0, copy=False)

    def _get_production_value_in_currency(self):
        """Same quantity times unit price the core uses in ``_get_value_from_production``."""
        self.ensure_one()
        if not self.production_id or self.product_id.with_company(self.company_id).cost_method not in (
            "fifo",
            "average",
        ):
            return super()._get_production_value_in_currency()
        return self._get_valued_qty() * self.price_unit_in_currency
