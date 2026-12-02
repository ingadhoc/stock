from odoo import fields, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _cal_price(self, consumed_moves):
        """Give the produced moves a unit price in currency, next to the core's ``price_unit``.

        The core values the order at what it consumed plus the work centers and the extra
        cost, and shares that among the finished product and the byproducts. In currency the
        components count at their own value in currency, so the finished product keeps the
        rate its components came in at, and only the work centers and the extra cost are
        converted, at today's rate. Each produced move then takes, in currency, the same
        share of that total that the core gave it in company currency.
        """
        res = super()._cal_price(consumed_moves)
        produced_moves = self.move_finished_ids.filtered(
            lambda m: m.state not in ("done", "cancel") and m.product_uom.compare(m.quantity, 0) > 0
        )
        company = self.company_id
        components_value = sum(consumed_moves.mapped("value"))
        other_costs = self._get_other_costs_for_price(produced_moves)
        total_cost = components_value + other_costs
        date = fields.Date.context_today(self)
        for move in produced_moves:
            currency = move.product_id.with_company(company).valuation_currency_id
            if not currency or not move.price_unit:
                move.price_unit_in_currency = 0
                continue
            components_value_in_currency = sum(
                component.value_in_currency
                if component.product_id.with_company(company).valuation_currency_id == currency
                else company.currency_id._convert(component.value, currency, company, date, round=False)
                for component in consumed_moves
            )
            other_costs_in_currency = company.currency_id._convert(other_costs, currency, company, date, round=False)
            if company.currency_id.is_zero(total_cost):
                move.price_unit_in_currency = company.currency_id._convert(
                    move.price_unit, currency, company, date, round=False
                )
                continue
            move.price_unit_in_currency = (
                move.price_unit * (components_value_in_currency + other_costs_in_currency) / total_cost
            )
        return res

    def _get_other_costs_for_price(self, produced_moves):
        """Work centers plus extra cost of this order, as the core adds them in ``_cal_price``."""
        finished_moves = produced_moves.filtered(lambda m: m.product_id == self.product_id)
        quantity = sum(
            move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id) for move in finished_moves
        )
        return sum(work_order._cal_cost() for work_order in self.workorder_ids) + self.extra_cost * quantity
