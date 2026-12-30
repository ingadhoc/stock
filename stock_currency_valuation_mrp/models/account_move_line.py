from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _get_cogs_currency_ratio(self):
        """The cost of a kit in currency adds up its components, as ``mrp_account``'s
        ``stock.move._get_price_unit`` does in company currency.

        Each component weighs what the core gives it in the kit price, at the rate its own
        moves carry. One valued in no currency, or in another one, is converted at the date
        of its moves, as in a production.
        """
        self.ensure_one()
        product = self.product_id
        kit_moves = self.cogs_move_ids.filtered(lambda m: m.bom_line_id.bom_id.type == "phantom")
        # Without its bill of materials the core takes the cost of the kit product.
        if not kit_moves or not self.env["mrp.bom"]._bom_find(product, bom_type="phantom")[product]:
            return super()._get_cogs_currency_ratio()
        currency = product.valuation_currency_id
        kit_price = kit_price_in_currency = 0.0
        for moves in kit_moves.grouped("bom_line_id").values():
            component_price = moves._get_price_unit(product=product, include_consigned=True)
            value = sum(moves.mapped("value"))
            if not component_price or not value:
                continue
            value_in_currency = sum(
                move.value_in_currency
                if move.valuation_currency_id == currency
                else move.company_id.currency_id._convert(move.value, currency, move.company_id, move.date, round=False)
                for move in moves
            )
            kit_price += component_price
            kit_price_in_currency += component_price * value_in_currency / value
        return kit_price_in_currency / kit_price if kit_price else 0.0
