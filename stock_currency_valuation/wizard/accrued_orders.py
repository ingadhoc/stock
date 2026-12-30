from odoo import models


class AccountAccruedOrdersWizard(models.TransientModel):
    _inherit = "account.accrued.orders.wizard"

    def _get_accrual_pending_cogs_vals(self, order_lines, accrual_entry_date):
        """The stock valuation line of an accrual carries its amount in the valuation
        currency, so the balance in currency of the stock account does not drift while the
        accrual is alive (PO decision in task 76658). The reversal copies it back.

        - Purchase in the valuation currency: the core's own amount, in the order currency.
        - Purchase in another currency: the company amount converted at the accrual date.
        - Sale: quantity times the cost in currency, as a delivery is valued. The core books
          these lines at cost, with no amount in the order currency.
        - Account shared by products valued in different currencies: company currency, as
          its closing.

        The counterpart stays as the core builds it, as on the other entries.

        The core is called one order line at a time to know which line each vals come from:
        the vals carry no product nor quantity. ``stock_account_ux`` calls this method the
        same way to name the product on each stock line, and matches by the vals, so they
        come out the same both times.
        """
        if order_lines._name not in ("purchase.order.line", "sale.order.line"):
            return super()._get_accrual_pending_cogs_vals(order_lines, accrual_entry_date)
        vals_list = []
        counterpart_vals_list = []
        for order_line in order_lines:
            line_vals_list, line_counterpart_vals_list = super()._get_accrual_pending_cogs_vals(
                order_line, accrual_entry_date
            )
            for vals in line_vals_list:
                self._set_accrual_amount_in_currency(vals, order_line, accrual_entry_date)
            vals_list += line_vals_list
            counterpart_vals_list += line_counterpart_vals_list
        return vals_list, self._merge_aml_vals(counterpart_vals_list)

    def _set_accrual_amount_in_currency(self, vals, order_line, accrual_entry_date):
        order = order_line.order_id
        company = order.company_id
        product = order_line.product_id.with_company(company)
        currency = product.valuation_currency_id
        is_sale = order_line._name == "sale.order.line"
        # A sale in the valuation currency brings the currency with a zero amount.
        if not currency or (not is_sale and vals.get("currency_id") == currency.id):
            return
        balance = vals["debit"] - vals["credit"]
        in_company_currency = {"currency_id": company.currency_id.id, "amount_currency": balance}
        if currency == company.currency_id or company._get_account_valuation_currencies(vals["account_id"]) != currency:
            vals.update(in_company_currency)
            return
        if is_sale:
            qty_to_invoice = self._get_accrual_qty_price_and_amount(order_line)[0]
            # Same quantity the core multiplies by the cost in company currency. The cost
            # can be negative, and not in both currencies.
            amount_currency = currency.round(-qty_to_invoice * product.standard_price_in_currency)
            if not company._amount_currency_fits_balance(balance, amount_currency):
                vals.update(in_company_currency)
                return
        else:
            amount_currency = company.currency_id._convert(balance, currency, company, accrual_entry_date)
        vals.update({"currency_id": currency.id, "amount_currency": amount_currency})
