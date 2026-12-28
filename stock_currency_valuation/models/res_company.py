from collections import defaultdict

from odoo import models
from odoo.fields import Domain


class ResCompany(models.Model):
    _inherit = "res.company"

    def get_inventory_value_in_currency(self, accounts_by_product=None, at_date=None):
        """Inventory value per ``(valuation account, secondary currency)``.

        Twin of ``get_inventory_value``, which answers the same in company currency. Keyed by
        currency as well because one valuation account can gather products valued in
        different secondary currencies; products without one contribute nothing.
        """
        self.ensure_one()
        value_by_account = defaultdict(float)
        if not accounts_by_product:
            accounts_by_product = self.with_context(prefetch_fields=False)._get_accounts_by_product(at_date)
        for product, accounts in accounts_by_product.items():
            scoped = product.with_company(self)
            currency = scoped.valuation_currency_id
            if not currency:
                continue
            value_by_account[accounts["valuation"], currency] += scoped.with_context(
                to_date=at_date
            ).total_value_in_currency
        return value_by_account

    def get_inventory_accounting_value_in_currency(self, accounts_by_product=None, at_date=None):
        """Booked value per ``(valuation account, secondary currency)``, off the
        ``amount_currency`` of the posted journal items.

        Twin of ``get_inventory_accounting_value``. It only sees what was booked WITH a secondary
        amount, so entries posted before this module did carry none and contribute zero —
        the column is not retroactive, and that is documented rather than estimated.

        Lines expressed in the company currency are left out on purpose: their
        ``amount_currency`` mirrors the balance and adding it would double the company
        figure into a secondary total.
        """
        self.ensure_one()
        if not accounts_by_product:
            accounts_by_product = self._get_accounts_by_product(at_date)
        account_data = defaultdict(float)
        currencies = self.env["res.currency"]
        accounts = self.env["account.account"]
        for product, product_accounts in accounts_by_product.items():
            currency = product.with_company(self).valuation_currency_id
            if not currency:
                continue
            currencies |= currency
            accounts |= product_accounts["valuation"]
        if not (currencies and accounts):
            return account_data
        domain = Domain(
            [
                ("account_id", "in", accounts.ids),
                ("company_id", "=", self.id),
                ("parent_state", "=", "posted"),
                ("currency_id", "in", currencies.ids),
            ]
        )
        if at_date:
            domain &= Domain([("date", "<=", at_date)])
        grouped = self.env["account.move.line"]._read_group(
            domain, ["account_id", "currency_id"], ["amount_currency:sum"]
        )
        for account, currency, amount in grouped:
            account_data[account, currency] += amount
        return account_data

    def _get_valuation_currency_by_account(self, accounts_by_product):
        """The single secondary currency of each valuation account, or nothing.

        A journal item carries ONE currency, so an account gathering products valued in
        different secondary currencies cannot state them all: such an account is left out
        and its closing stays in company currency, the same "one or none" rule the
        valuation wizard applies to its draft.

        Products valued in NO secondary currency do not disqualify the account (PO
        decision, task 76658): the closing is split into one line per product, and each
        product valued in the currency takes its own amount in it while the others stay in
        company currency (see ``_balance_valuation_extra_vals``).
        """
        currencies_by_account = defaultdict(lambda: self.env["res.currency"])
        for product, accounts in accounts_by_product.items():
            currency = product.with_company(self).valuation_currency_id
            if currency:
                currencies_by_account[accounts["valuation"]] |= currency
        return {account: currencies for account, currencies in currencies_by_account.items() if len(currencies) == 1}

    def _get_account_valuation_currencies(self, account_id):
        """Secondary currencies of the products valued on the account: the rule of
        ``_get_valuation_currency_by_account`` for a single account, without going through
        every product."""
        self.ensure_one()
        currencies = self.env["res.currency"]
        categories = self.env["product.category"].sudo().with_company(self).search([])
        groups = (
            self.env["product.template"]
            .sudo()
            .with_company(self)
            .with_context(active_test=False)
            ._read_group(
                [
                    ("categ_id", "in", categories.filtered("valuation_currency_id").ids),
                    ("is_storable", "=", True),
                    ("company_id", "in", [False, self.id]),
                ],
                ["categ_id"],
                ["id:min"],
            )
        )
        for category, template_id in groups:
            template = self.env["product.template"].sudo().with_company(self).browse(template_id)
            if template._get_product_accounts()["stock_valuation"].id == account_id:
                currencies |= category.with_company(self).valuation_currency_id
        return currencies

    def _annotate_valuation_vals(self, vals_list, accounts_by_product, at_date=None):
        """Put the secondary amount on the closing vals, before they are split per product.

        The variation being booked is inventory value minus what is already booked, the
        same shape ``_get_stock_valuation_account_vals`` uses in company currency. The
        location-reclassification ``extra_balance`` is NOT netted here: it is a
        company-currency notion today, with no secondary twin, so netting it would mix
        units.

        Each pair of vals carries the amount with opposite signs, so the entry adds up to
        zero in the secondary currency too. A counterpart whose balance goes the other way
        cannot carry it (``_check_amount_currency_balance_sign``): pesos and dollars moving
        in opposite directions, by the rates or by products valued in no currency on the
        same account. It stays in company currency rather than failing the closing.
        """
        vals_list = super()._annotate_valuation_vals(vals_list, accounts_by_product, at_date=at_date)
        if not vals_list:
            return vals_list
        currency_by_account = self._get_valuation_currency_by_account(accounts_by_product)
        if not currency_by_account:
            return vals_list
        inventory = self.get_inventory_value_in_currency(accounts_by_product, at_date)
        booked = self.get_inventory_accounting_value_in_currency(accounts_by_product, at_date)
        Account = self.env["account.account"]
        # Walked TWO BY TWO: the vals come as pairs —valuation leg plus counterpart, as
        # ``_prepare_inventory_aml_vals`` returns them— and BOTH have to be annotated.
        for first, second in zip(vals_list[0::2], vals_list[1::2]):
            legs = {}
            for vals in (first, second):
                account = Account.browse(vals["account_id"])
                if account in currency_by_account:
                    legs[account] = vals
            # A pair that cannot be told apart is left alone rather than annotated wrongly:
            # an odd tail, or both legs being valuation accounts (one account's counterpart
            # is another product's valuation account).
            if len(legs) != 1:
                continue
            account, valuation_vals = next(iter(legs.items()))
            currency = currency_by_account[account]
            balance_in_currency = currency.round(
                inventory.get((account, currency), 0.0) - booked.get((account, currency), 0.0)
            )
            if currency.is_zero(balance_in_currency):
                continue
            for vals in (first, second):
                amount = balance_in_currency if vals is valuation_vals else -balance_in_currency
                # The valuation leg is annotated anyway: it is split per product next, and
                # each share is checked on its own there.
                if vals is valuation_vals or self._amount_currency_fits_balance(vals["balance"], amount):
                    vals["currency_id"] = currency.id
                    vals["amount_currency"] = amount
        return vals_list

    @staticmethod
    def _amount_currency_fits_balance(balance, amount_currency):
        """Whether a journal item can carry both: core requires them on the same side."""
        return (balance >= 0 and amount_currency >= 0) or (balance <= 0 and amount_currency <= 0)

    def _split_valuation_vals_by_product(self, vals_list, accounts_by_product, at_date=None, deltas_by_product=None):
        """When each product takes its own pending difference (the full closing), give it
        its own difference in the secondary currency too, instead of a share of the
        account's amount prorated by the company-currency balances, which hands a product
        an amount that is not its own: one valued in no currency, or one whose layers came
        in at another rate (ingadhoc/stock#1087).

        What no line could carry is booked on lines in currency only (see
        ``_get_valuation_vals_in_currency_only``).

        A closing filtered by Movement Type passes its own ``deltas_by_product`` and keeps
        the proration: there is no per-origin secondary value to book per product.
        """
        if deltas_by_product is not None:
            return super()._split_valuation_vals_by_product(
                vals_list, accounts_by_product, at_date=at_date, deltas_by_product=deltas_by_product
            )
        deltas_in_currency = self._get_pending_valuation_deltas_in_currency(accounts_by_product, at_date)
        company = self.with_context(valuation_deltas_in_currency=deltas_in_currency)
        vals_list = super(ResCompany, company)._split_valuation_vals_by_product(
            vals_list, accounts_by_product, at_date=at_date
        )
        return vals_list + self._get_valuation_vals_in_currency_only(
            vals_list, self._get_valuation_currency_by_account(accounts_by_product), deltas_in_currency
        )

    def _get_valuation_vals_in_currency_only(self, vals_list, currency_by_account, deltas_in_currency):
        """Lines with no balance for the difference in currency the closing lines do not
        carry: the company amount of the product is already right (a bill in company
        currency) or moves the other way. Against the same counterpart account, so the
        entry adds up to zero in the secondary currency too.
        """
        pending = dict(deltas_in_currency)
        totals = defaultdict(float)
        counterparts = {}
        for account, currency in currency_by_account.items():
            counterpart = account.account_stock_variation_id or self.expense_account_id
            if counterpart and currency != self.currency_id:
                counterparts[account.id] = (counterpart.id, currency)
        counterpart_keys = set(counterparts.values())
        for vals in vals_list:
            account_id = vals["account_id"]
            amount = vals.get("amount_currency") or 0.0
            counterpart_id, currency = counterparts.get(account_id, (None, None))
            if currency and vals.get("currency_id") == currency.id:
                totals[counterpart_id, currency] += amount
                if (account_id, vals.get("product_id")) in pending:
                    pending[account_id, vals["product_id"]] -= amount
                continue
            line_currency = self.env["res.currency"].browse(vals.get("currency_id"))
            if (account_id, line_currency) in counterpart_keys:
                totals[account_id, line_currency] += amount

        def line_vals(account_id, currency, amount, product=None):
            label = self.env._("Closing: Stock Variation in %(currency)s", currency=currency.name)
            return {
                "account_id": account_id,
                "name": f"{label} - {product.display_name}" if product else label,
                "product_id": product.id if product else False,
                "balance": 0.0,
                "currency_id": currency.id,
                "amount_currency": amount,
            }

        new_vals_list = []
        for (account_id, product_id), amount in pending.items():
            if account_id not in counterparts:
                continue
            counterpart_id, currency = counterparts[account_id]
            amount = currency.round(amount)
            if currency.is_zero(amount):
                continue
            product = self.env["product.product"].browse(product_id)
            new_vals_list.append(line_vals(account_id, currency, amount, product))
            totals[counterpart_id, currency] += amount
        for (counterpart_id, currency), total in totals.items():
            total = currency.round(total)
            if not currency.is_zero(total):
                new_vals_list.append(line_vals(counterpart_id, currency, -total))
        return new_vals_list

    def _get_pending_valuation_deltas_in_currency(self, accounts_by_product, at_date=None):
        """Each product's inventory value in the secondary currency minus the
        ``amount_currency`` already booked for it, by ``(account id, product id)``."""
        currency_by_account = self._get_valuation_currency_by_account(accounts_by_product)
        products = self.env["product.product"].browse(
            product.id
            for product, accounts in accounts_by_product.items()
            if accounts.get("valuation") in currency_by_account and product.with_company(self).valuation_currency_id
        )
        if not products:
            return {}
        domain = Domain(
            [
                ("account_id", "in", [account.id for account in currency_by_account]),
                ("company_id", "=", self.id),
                ("parent_state", "=", "posted"),
                ("product_id", "in", products.ids),
                ("currency_id", "in", [currency.id for currency in currency_by_account.values()]),
            ]
        )
        if at_date:
            domain &= Domain([("date", "<=", at_date)])
        booked = {
            (account.id, product.id, currency): amount
            for account, product, currency, amount in self.env["account.move.line"]._read_group(
                domain, ["account_id", "product_id", "currency_id"], ["amount_currency:sum"]
            )
        }
        deltas = {}
        for product in products:
            account = accounts_by_product[product]["valuation"]
            currency = currency_by_account[account]
            inventory_value = product.with_company(self).with_context(to_date=at_date).total_value_in_currency
            deltas[account.id, product.id] = inventory_value - booked.get((account.id, product.id, currency), 0.0)
        return deltas

    def _get_valuation_val_extra_vals(self, vals, balance, net):
        """Prorate the secondary amount with the SAME denominator as the balance.

        Only ``debit`` / ``credit`` are re-split by the base, and every other key is copied
        verbatim onto every product line — right for the account or the label, wrong for an
        amount: N lines would each carry the full secondary amount, the entry would still
        add up in company currency, and would not in the other one.

        Left unrounded on purpose: ``_balance_valuation_extra_vals`` rounds the whole split
        at once, which is the only place the cent lost between the shares can be seen.
        """
        res = super()._get_valuation_val_extra_vals(vals, balance, net)
        if vals.get("amount_currency") and net:
            res["amount_currency"] = vals["amount_currency"] * balance / net
        return res

    def _balance_valuation_extra_vals(self, vals, product_vals):
        """Settle the secondary amount of each line of the split.

        With the deltas of the full closing, each product valued in the currency takes its
        own difference, each product valued in none goes back to company currency, and the
        line with no product takes what is left. Otherwise the prorated shares are rounded
        and the leftover cent goes to the largest one, so the split adds up to the amount
        of the line it came from: three products sharing 100 take 33,33 each and 0,01 would
        go missing, unnoticed, since the entry balances in company currency.

        A share whose balance goes the other way stays in company currency (see
        ``_annotate_valuation_vals``).
        """
        product_vals = super()._balance_valuation_extra_vals(vals, product_vals)
        amount_currency = vals.get("amount_currency")
        currency = self.env["res.currency"].browse(vals.get("currency_id"))
        if not (amount_currency and currency):
            return product_vals
        deltas = self.env.context.get("valuation_deltas_in_currency") or {}
        if any((vals["account_id"], share.get("product_id")) in deltas for share in product_vals):
            unattributed = []
            assigned = 0.0
            for share in product_vals:
                if not share.get("product_id"):
                    unattributed.append(share)
                    continue
                key = (vals["account_id"], share["product_id"])
                share["amount_currency"] = currency.round(deltas[key]) if key in deltas else None
                if share["amount_currency"] is not None:
                    assigned += share["amount_currency"]
            for share in unattributed:
                share["amount_currency"] = currency.round(amount_currency - assigned)
                assigned = amount_currency
        else:
            shares = [share for share in product_vals if share.get("amount_currency")]
            for share in shares:
                share["amount_currency"] = currency.round(share["amount_currency"])
            leftover = currency.round(amount_currency - sum(share["amount_currency"] for share in shares))
            if shares and not currency.is_zero(leftover):
                largest = max(shares, key=lambda share: abs(share["amount_currency"]))
                largest["amount_currency"] = currency.round(largest["amount_currency"] + leftover)
        for share in product_vals:
            amount = share.get("amount_currency")
            if amount is None or not self._amount_currency_fits_balance(share["balance"], amount):
                # Company currency: the product is valued in none, or its two amounts go
                # opposite ways.
                share["currency_id"] = self.currency_id.id
                share["amount_currency"] = share["balance"]
        return product_vals
