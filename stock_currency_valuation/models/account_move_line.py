from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _sync_cogs_amount_currency(self):
        """The cost of goods sold of these customer invoice lines takes the amount in
        currency of the delivery off the stock valuation account. The expense line stays in
        company currency.

        Done after the fact, as ``stock.move._sync_entry_amount_currency``: the core moves
        the cost on the balance only, before the value in currency is recomputed. Within a
        locked period the invoice is not touched: its correction entry takes the
        difference, or the next closing if there is none.
        """
        currencies_by_account = {}
        for line in self.sudo():
            move = line.move_id
            company = move.company_id
            product = line.product_id.with_company(company)
            currency = product.valuation_currency_id
            if not currency or currency == company.currency_id or not move.is_sale_document(include_receipts=True):
                continue
            account = product._get_product_accounts()["stock_valuation"]
            if (company, account) not in currencies_by_account:
                currencies_by_account[company, account] = company._get_account_valuation_currencies(account.id)
            if currencies_by_account[company, account] != currency:
                continue
            accounts = product.product_tmpl_id.get_product_accounts(fiscal_pos=move.fiscal_position_id)
            stock_lines = self.sudo().search(
                [
                    ("cogs_origin_id", "=", line.id),
                    ("account_id", "=", accounts["stock_valuation"].id),
                    ("parent_state", "!=", "cancel"),
                ],
                order="id",
            )
            open_line = stock_lines.filtered(
                lambda aml: not aml.company_id._get_lock_date_violations(aml.date, purchase=False)
            )[-1:]
            if not open_line:
                continue
            ratio = line.with_company(company)._get_cogs_currency_ratio()
            other_lines = (stock_lines - open_line).filtered(lambda aml, currency=currency: aml.currency_id == currency)
            amount = currency.round(
                sum(stock_lines.mapped("balance")) * ratio - sum(other_lines.mapped("amount_currency"))
            )
            vals = {"currency_id": currency.id, "amount_currency": amount, "balance": open_line.balance}
            if not company._amount_currency_fits_balance(open_line.balance, amount):
                vals.update({"currency_id": company.currency_id.id, "amount_currency": open_line.balance})
            if open_line.currency_id.id != vals["currency_id"] or open_line.amount_currency != vals["amount_currency"]:
                open_line.with_context(check_move_validity=False).write(vals)

    def _get_cogs_currency_ratio(self):
        """Value in currency over company value of what ``_get_cogs_value`` values: the
        stock moves of the line or, while there are none, the cost of the product."""
        self.ensure_one()
        product = self.product_id
        moves = self.cogs_move_ids
        if moves and moves.product_id == product:
            value = sum(moves.mapped("value"))
            value_in_currency = sum(moves.mapped("value_in_currency"))
        elif product.cost_method == "fifo" and not moves:
            quantity = self._get_cogs_qty()
            value = product._get_fifo_value(quantity)
            value_in_currency = product._get_fifo_value_in_currency(quantity)
        else:
            value = product.standard_price
            value_in_currency = product.standard_price_in_currency
        return value_in_currency / value if value else 0.0
