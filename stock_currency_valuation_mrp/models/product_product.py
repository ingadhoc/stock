from datetime import datetime, timedelta

from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _correct_inventory_valuation_in_currency(self, from_date):
        """Take a change in the amount in currency of a component on to what was made with it.

        Twin of the propagation in ``mrp_account``'s ``stock.move._set_value``, which only
        looks at the company currency and misses a correction made in currency alone. Only
        from there: a new cost method does not reach the productions in either currency.
        """
        if not self.env.context.get("propagate_value_in_currency"):
            return super()._correct_inventory_valuation_in_currency(from_date)
        components = self.filtered(lambda p: p.valuation_currency_id and p.cost_method in ("fifo", "average"))
        boundary = from_date - timedelta(seconds=1) if from_date != datetime.min else from_date
        # sudo: whoever posts the bill of a component may have no access to manufacturing.
        consumed_moves = (
            self.env["stock.move"]
            .sudo()
            .search(
                [
                    ("product_id", "in", components.ids),
                    ("company_id", "=", self.env.company.id),
                    ("date", ">=", boundary),
                    ("is_out", "=", True),
                    ("raw_material_production_id.state", "=", "done"),
                ]
            )
        )
        old_values = {move: move.value_in_currency for move in consumed_moves}
        super()._correct_inventory_valuation_in_currency(from_date)
        changed_moves = consumed_moves.filtered(lambda move: move.value_in_currency != old_values[move])
        produced_moves = changed_moves.raw_material_production_id.move_finished_ids.filtered(
            lambda move: move.is_in and move._get_production_value_in_currency() is not None
        )
        if produced_moves:
            produced_moves._set_value_in_currency({})
            produced_moves.product_id._correct_inventory_valuation_in_currency(min(produced_moves.mapped("date")))
        return None
