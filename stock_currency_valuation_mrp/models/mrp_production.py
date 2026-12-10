from odoo import fields, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _cal_price(self, consumed_moves):
        """Give the produced moves a unit price in currency, next to the core's ``price_unit``.

        The core values the order at what it consumed plus the work centers and the extra
        cost, and shares that among the finished product and the byproducts. In currency the
        components count at their own value in currency, so the finished product keeps the
        rate its components came in at. The work centers are converted at today's rate, and
        so is the extra cost, unless it is the service of a subcontracting receipt (see
        ``_get_extra_cost_in_currency``). Each produced move then takes, in currency, the
        same share of that total that the core gave it in company currency.
        """
        res = super()._cal_price(consumed_moves)
        produced_moves = self.move_finished_ids.filtered(
            lambda m: m.state not in ("done", "cancel") and m.product_uom.compare(m.quantity, 0) > 0
        )
        company = self.company_id
        components_value = sum(consumed_moves.mapped("value"))
        work_center_cost, extra_cost = self._get_other_costs_for_price(produced_moves)
        total_cost = components_value + work_center_cost + extra_cost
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
            other_costs_in_currency = company.currency_id._convert(
                work_center_cost, currency, company, date, round=False
            ) + self._get_extra_cost_in_currency(extra_cost, currency, date)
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
        """Work centers and extra cost of this order, as the core adds them in ``_cal_price``."""
        finished_moves = produced_moves.filtered(lambda m: m.product_id == self.product_id)
        quantity = sum(
            move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id) for move in finished_moves
        )
        return sum(work_order._cal_cost() for work_order in self.workorder_ids), self.extra_cost * quantity

    def _get_extra_cost_in_currency(self, extra_cost, currency, date):
        """The extra cost of this order in ``currency``.

        In a subcontracting order the extra cost is the subcontractor's service, which
        mrp_subcontracting_account takes off the receipt (its bill or its purchase order).
        It is converted at the rate the receipt is valued at, like any other purchase, not
        at today's rate. Any other extra cost is converted at today's rate.
        """
        receipt = self._get_subcontract_receipt()
        if receipt and receipt.with_company(self.company_id).valuation_currency_id == currency:
            return receipt._convert_to_valuation_currency(extra_cost)
        return self.company_id.currency_id._convert(extra_cost, currency, self.company_id, date, round=False)

    def _get_subcontract_receipt(self):
        """The receipt of a subcontracting order, picked as mrp_subcontracting_account does."""
        finished_moves = self.move_finished_ids.filtered(lambda m: m.product_id == self.product_id)
        receipt = finished_moves.move_dest_ids.filtered(lambda m: m.state == "done")[-1:]
        # is_subcontract comes from mrp_subcontracting, which is not a dependency of this module.
        if "is_subcontract" not in receipt._fields or not receipt.is_subcontract:
            return self.env["stock.move"]
        return receipt
