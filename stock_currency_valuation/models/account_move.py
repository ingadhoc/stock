from odoo import Command, api, models


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("cost_change_without_currency"):
            for vals in vals_list:
                layer_ids = [
                    layer_id
                    for command in vals.get("stock_valuation_layer_ids", [])
                    if command[0] == Command.SET
                    for layer_id in command[2]
                ]
                currency = self.env["stock.valuation.layer"].browse(layer_ids).valuation_currency_id[:1]
                if not currency:
                    continue
                # the entry of a cost changed in company currency carries 0 in the valuation currency
                for command in vals.get("line_ids", []):
                    if command[0] == Command.CREATE:
                        command[2].update({"currency_id": currency.id, "amount_currency": 0.0})
        return super().create(vals_list)
