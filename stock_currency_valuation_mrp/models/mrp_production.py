from odoo import fields, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _cal_price(self, consumed_moves):
        """Give each produced move, in currency, the share of the order cost the core gave it."""
        res = super()._cal_price(consumed_moves)
        produced_moves = self.move_finished_ids.filtered(lambda m: m.state not in ("done", "cancel") and m.quantity > 0)
        finished_moves = produced_moves.filtered(lambda m: m.product_id == self.product_id)
        quantity = sum(
            move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id) for move in finished_moves
        )
        component_layers = consumed_moves.sudo().stock_valuation_layer_ids
        work_center_cost = sum(work_order._cal_cost() for work_order in self.workorder_ids)
        # Same total the core shares in mrp_account's _cal_price
        total_cost = -sum(component_layers.mapped("value")) + work_center_cost + self.extra_cost * quantity
        ratios = {}
        for move in produced_moves:
            product = move.product_id.with_company(self.company_id)
            currency = product.valuation_currency_id
            if (
                not currency
                or not move.price_unit
                or product.cost_method not in ("fifo", "average")
                or self.company_id.currency_id.is_zero(total_cost)
            ):
                # The move falls back to its price converted at the rate of the day
                move.price_unit_in_currency = 0
                continue
            if currency not in ratios:
                ratios[currency] = (
                    self._get_cost_in_currency(component_layers, work_center_cost, finished_moves, quantity, currency)
                    / total_cost
                )
            move.price_unit_in_currency = move.price_unit * ratios[currency]
        return res

    def _get_cost_in_currency(self, component_layers, work_center_cost, finished_moves, quantity, currency):
        """The order's total cost in ``currency``, components at their own value in currency."""
        company = self.company_id
        in_currency = component_layers.filtered(
            lambda layer: layer.with_company(company).valuation_currency_id == currency
        )
        cost = -sum(in_currency.mapped("value_in_currency"))
        company_cost = work_center_cost - sum((component_layers - in_currency).mapped("value"))
        receipt = finished_moves.move_dest_ids.filtered(lambda m: m.state == "done")[-1:]
        # Same receipt mrp_subcontracting_account takes the extra cost from. is_subcontract comes
        # from mrp_subcontracting, which is not a dependency of this module.
        if (
            "is_subcontract" in receipt._fields
            and receipt.is_subcontract
            and receipt.product_id.with_company(company).valuation_currency_id == currency
        ):
            cost += receipt._get_currency_price_unit() * quantity
        else:
            company_cost += self.extra_cost * quantity
        return cost + company.currency_id._convert(company_cost, currency, company, fields.Date.today(), round=False)
