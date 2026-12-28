from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _create_cogs_lines(self):
        lines = super()._create_cogs_lines()
        lines.cogs_origin_id._sync_cogs_amount_currency()
        return lines

    def _get_price_difference_lines_vals(self):
        """The price difference of a standard cost product takes the difference in the
        valuation currency off the stock valuation account too, when the bill is in that
        currency (PO decision in task 76658).

        The bill line books the billed amount in currency on the stock valuation account,
        and the inventory holds the standard cost in currency: without this, the account
        keeps the billed amount in currency until the closing. The core books these lines in
        company currency (``display_type`` ``cogs``); the price difference line stays so, as
        the counterparts of the other entries do.

        A bill in another currency books no amount in the valuation currency on its line,
        so there is nothing to take off. A difference that goes the other way in currency
        than in company currency stays in company currency (see
        ``res.company._annotate_valuation_vals``).
        """
        lines_vals_list = super()._get_price_difference_lines_vals()
        invoice_lines = self.env["account.move.line"].browse(
            {vals["cogs_origin_id"] for vals in lines_vals_list if vals.get("cogs_origin_id")}
        )
        for line in invoice_lines:
            product = line.product_id.with_company(self.company_id)
            currency = product.valuation_currency_id
            if not currency or currency != self.currency_id:
                continue
            standard_value_in_currency = (
                product.uom_id._compute_price(product.standard_price_in_currency, line.product_uom_id) * line.quantity
            )
            amount_currency = currency.round(-self.direction_sign * (line.price_subtotal - standard_value_in_currency))
            if currency.is_zero(amount_currency):
                continue
            for vals in lines_vals_list:
                if vals.get("cogs_origin_id") != line.id or vals["account_id"] != line.account_id.id:
                    continue
                if self.env["res.company"]._amount_currency_fits_balance(vals["balance"], amount_currency):
                    vals.update({"currency_id": currency.id, "amount_currency": amount_currency})
        return lines_vals_list
