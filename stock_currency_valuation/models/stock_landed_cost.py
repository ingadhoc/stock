from odoo import api, fields, models
from odoo.tools import float_round


class StockLandedCost(models.Model):
    _inherit = "stock.landed.cost"

    valuation_currency_id = fields.Many2one(
        "res.currency",
        string="Secondary Currency Valuation",
        compute="_compute_valuation_currency_id",
        help="If no rate is defined, the rate of the confirmation date is used.",
    )
    inverse_currency_rate = fields.Float(
        string="Exchange Rate",
        compute="_compute_inverse_currency_rate",
        inverse="_inverse_currency_rate",
    )
    currency_rate = fields.Float(
        digits=0,
        copy=False,
    )

    @api.depends("currency_rate")
    def _compute_inverse_currency_rate(self):
        for rec in self:
            rec.inverse_currency_rate = 1 / rec.currency_rate if rec.currency_rate else 0

    def _inverse_currency_rate(self):
        for rec in self:
            rec.currency_rate = 1 / rec.inverse_currency_rate if rec.inverse_currency_rate else 0

    @api.depends("picking_ids")
    def _compute_valuation_currency_id(self):
        for rec in self:
            valuation_currency_id = rec.picking_ids.with_company(rec.company_id.id).mapped("valuation_currency_id")
            if len(valuation_currency_id) == 1:
                rec.valuation_currency_id = valuation_currency_id.id
            else:
                rec.valuation_currency_id = False

    def get_valuation_lines(self):
        """Take the original value in currency off the move, as the core takes ``former_cost``.

        The move already holds its value in the secondary currency, valued at the rate of its
        receipt (plus the landed costs validated before). Converting ``former_cost`` with the
        rate of this landed cost instead values the receipt again at another rate: a receipt
        of USD 10 at 1000 showed USD 8.33 with a landed cost at 1200.
        """
        lines = super().get_valuation_lines()
        moves = self.env["stock.move"].browse([vals["move_id"] for vals in lines])
        for vals, move in zip(lines, moves, strict=True):
            if move.with_company(self.company_id).valuation_currency_id:
                # Positive also for an outgoing move, like the core's ``former_cost``.
                vals["former_cost_in_currency"] = -move.value_in_currency if move.is_out else move.value_in_currency
        return lines


class StockValuationAdjustmentLines(models.Model):
    _inherit = "stock.valuation.adjustment.lines"

    # The product's own currency: a landed cost may also reach products valued in none.
    valuation_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_valuation_currency_id",
        store=True,
    )
    # Not computed: set by ``stock.landed.cost.get_valuation_lines`` from the move, like the
    # core's ``former_cost``. Recomputing it later would read a move that already includes
    # this landed cost.
    former_cost_in_currency = fields.Monetary(
        string="Original Value in Currency",
        currency_field="valuation_currency_id",
    )
    additional_landed_cost_in_currency = fields.Monetary(
        string="Additional Landed Cost in Currency",
        currency_field="valuation_currency_id",
        compute="_compute_amounts_in_currency",
        store=True,
    )
    final_cost_in_currency = fields.Monetary(
        string="New Value in Currency",
        currency_field="valuation_currency_id",
        compute="_compute_amounts_in_currency",
        store=True,
    )

    @api.depends("product_id.categ_id.valuation_currency_id", "cost_id.company_id")
    def _compute_valuation_currency_id(self):
        for line in self:
            line.valuation_currency_id = line.product_id.with_company(line.cost_id.company_id).valuation_currency_id

    def _get_currency_rate(self):
        """Return the effective rate to convert from company currency to valuation currency.

        If a manual rate is set on the landed cost, use it, but only for a line in the
        currency of the landed cost. Otherwise the rate of the date of the landed cost, not
        today's: recomputing later would take another rate.
        """
        self.ensure_one()
        if self.cost_id.currency_rate and self.valuation_currency_id == self.cost_id.valuation_currency_id:
            return self.cost_id.currency_rate
        if not self.valuation_currency_id or self.valuation_currency_id == self.currency_id:
            return 1.0
        date = self.cost_id.date or fields.Date.context_today(self)
        return self.currency_id._get_conversion_rate(
            from_currency=self.currency_id,
            to_currency=self.valuation_currency_id,
            company=self.cost_id.company_id,
            date=date,
        )

    @api.depends(
        "former_cost_in_currency",
        "additional_landed_cost",
        "valuation_currency_id",
        "cost_id.currency_rate",
        "cost_id.date",
    )
    def _compute_amounts_in_currency(self):
        """Only the additional cost is converted, with the rate of the landed cost: the
        original value is the move's own (see ``get_valuation_lines``)."""
        for line in self:
            if not line.valuation_currency_id:
                line.additional_landed_cost_in_currency = 0
                line.final_cost_in_currency = 0
                continue
            line.additional_landed_cost_in_currency = float_round(
                line.additional_landed_cost * line._get_currency_rate(),
                precision_rounding=line.valuation_currency_id.rounding,
            )
            line.final_cost_in_currency = line.former_cost_in_currency + line.additional_landed_cost_in_currency

    def _create_account_move_line(self, credit_account_id, debit_account_id, remaining_qty):
        """The stock valuation line of the landed cost entry carries the additional cost in
        the valuation currency, as the move's value in currency does. The counterpart stays
        as the core builds it: it is cleared by the landed cost bill, in its own currency."""
        commands = super()._create_account_move_line(credit_account_id, debit_account_id, remaining_qty)
        currency = self.valuation_currency_id
        amount = self.additional_landed_cost_in_currency
        if not currency or currency.is_zero(amount) or debit_account_id == credit_account_id:
            return commands
        for command in commands:
            vals = command[2]
            if vals.get("account_id") != debit_account_id:
                continue
            balance = vals.get("debit", 0.0) - vals.get("credit", 0.0)
            if (balance >= 0) == (amount >= 0):
                vals.update({"currency_id": currency.id, "amount_currency": amount})
        return commands
