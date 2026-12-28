from odoo import models


class StockValuationLayer(models.Model):
    _inherit = "stock.valuation.layer"

    def _compute_other_currency_values(self):
        """A produced layer takes its move's price in currency, not the rate of the day."""
        produced = self.filtered(
            lambda layer: layer.quantity > 0
            and layer.stock_move_id.price_unit_in_currency
            and layer.with_company(layer.company_id).valuation_currency_id
            and not layer.bypass_currency_valuation
            and not layer.value_in_currency
        )
        for layer in produced:
            # From the move's price, not from the rounded unit cost of the layer
            layer.unit_cost_in_currency = layer.stock_move_id.price_unit_in_currency
            layer.value_in_currency = layer.quantity * layer.stock_move_id.price_unit_in_currency
        return super(StockValuationLayer, self - produced)._compute_other_currency_values()
