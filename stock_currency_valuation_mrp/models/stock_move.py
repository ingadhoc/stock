from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _set_value(self, recompute_date=None, skip_check=False):
        # The core only takes a change of a component on to its productions from here.
        return super(StockMove, self.with_context(propagate_value_in_currency=True))._set_value(
            recompute_date=recompute_date, skip_check=skip_check
        )

    def _get_production_value_in_currency(self):
        """Twin of ``mrp_account``'s ``_get_value_from_production``: the same share the core
        gives this move of the cost of its order, taken from that cost in currency.

        The components count at their own amount in currency, so the finished product keeps
        the rate they came in at. The work centers and the extra cost are converted at the
        date of the move. In a subcontracting order the extra cost is the service, valued
        like any other purchase (see ``_get_subcontract_service_rate``).
        """
        self.ensure_one()
        # sudo: as the core values a move, whoever posts a bill may not read the order.
        move = self.sudo().with_company(self.company_id)
        currency = move.valuation_currency_id
        if not currency or not move.production_id or move.product_id.cost_method not in ("fifo", "average"):
            return super()._get_production_value_in_currency()
        production = move.production_id
        quantity = move._get_valued_qty()
        components = production.move_raw_ids.filtered(lambda m: m.state == "done")
        main_quantity = sum(
            m._get_valued_qty()
            for m in production.move_finished_ids
            if m.state == "done" and m.product_id == production.product_id
        )
        components_value = abs(sum(components.mapped("value")))
        work_center_cost = production.workorder_ids._cal_cost()
        extra_cost = production.extra_cost * main_quantity
        total_cost = components_value + work_center_cost + extra_cost

        same_currency = components.filtered(lambda m: m.valuation_currency_id == currency)
        components_in_currency = abs(sum(same_currency.mapped("value_in_currency")))
        other_components_value = abs(sum((components - same_currency).mapped("value")))
        total_in_currency = components_in_currency + move._convert_to_valuation_currency(
            other_components_value + work_center_cost, move.date
        )
        # What a bill posted after the production adds to the service (mrp_subcontracting_purchase).
        service_difference = move._get_value_from_account_move(quantity)["value"]
        service_rate = move._get_subcontract_service_rate(production.extra_cost * quantity + service_difference)
        if service_rate is None:
            total_in_currency += move._convert_to_valuation_currency(extra_cost, move.date)
            service_rate = 0
        else:
            total_in_currency += extra_cost * service_rate

        share = move._get_value_from_production(quantity)["value"] / total_cost if total_cost else 0
        return total_in_currency * share + service_difference * service_rate

    def _get_subcontract_service_rate(self, service_value):
        """Rate the service of the subcontractor is valued at in currency, or ``None`` when
        this move was not subcontracted. It follows the rules of any purchase receipt."""
        self.ensure_one()
        # is_subcontract comes from mrp_subcontracting, which is not a dependency of this module.
        if "is_subcontract" not in self._fields:
            return None
        receipt = self.move_dest_ids.filtered(lambda m: m.state == "done" and m.is_subcontract)[-1:]
        if not receipt:
            return None
        if not service_value:
            return 0
        if receipt.picking_id.currency_rate and not receipt._is_purchase_in_valuation_currency():
            return receipt.picking_id.currency_rate
        service_in_currency = receipt._get_purchase_value_in_currency(service_value, self._get_valued_qty())
        if service_in_currency is None:
            service_in_currency = receipt._convert_to_valuation_currency(service_value, receipt.date)
        return service_in_currency / service_value
