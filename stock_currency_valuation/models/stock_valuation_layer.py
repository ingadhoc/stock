from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_is_zero


class StockValuationLayer(models.Model):
    _inherit = "stock.valuation.layer"

    valuation_currency_id = fields.Many2one(related="categ_id.valuation_currency_id")
    unit_cost_in_currency = fields.Monetary(
        "Unit Value in currency",
        compute="_compute_other_currency_values",
        currency_field="valuation_currency_id",
        store=True,
    )
    value_in_currency = fields.Monetary(
        "Total Value incurrency",
        compute="_compute_other_currency_values",
        currency_field="valuation_currency_id",
        store=True,
    )
    product_tmpl_id = fields.Many2one(store=True)
    bypass_currency_valuation = fields.Boolean()
    manual_currency_rate = fields.Float(store=True, compute="_compute_manual_currency_rate")

    def move_is_return(self):
        return bool(
            self.stock_move_id.origin_returned_move_id
            and self.stock_move_id.origin_returned_move_id.sudo().stock_valuation_layer_ids
        )

    @api.depends("stock_landed_cost_id", "stock_move_id")
    def _compute_manual_currency_rate(self):
        for rec in self:
            if rec.stock_landed_cost_id:
                rec.manual_currency_rate = rec.stock_landed_cost_id.currency_rate
            elif rec.stock_move_id:
                rec.manual_currency_rate = rec.stock_move_id.picking_id.currency_rate
            else:
                rec.manual_currency_rate = False

    # Not on categ_id: changing a product category must not revalue its existing layers at today's cost.
    @api.depends("value", "bypass_currency_valuation", "stock_valuation_layer_id", "manual_currency_rate")
    def _compute_other_currency_values(self):
        for rec in self:
            # Agrego este hack para evitar recomputar este campo luego de la
            # creacion del registro cuando lo llamo desde action_validate_revaluation (╥﹏╥)
            # Otra posibilidad es remplazar el metodo del wizard cuando el producto tiene moneda secundaria.
            rec = rec.with_company(rec.company_id.id)
            if rec.value_in_currency:
                continue
            # rec.stock_valuation_layer_id
            if not rec.bypass_currency_valuation and rec.valuation_currency_id:
                if rec.stock_move_id and (
                    rec.stock_move_id._is_out()
                    or rec.stock_move_id.is_inventory
                    or (rec.quantity > 0 and rec.stock_move_id._is_unpriced_receipt())
                ):
                    # Si el movimento es de salida, de inventario o un ingreso sin precio, valor es el registrado en el producto
                    rec.value_in_currency = (
                        rec.product_id.with_company(rec.company_id.id).standard_price_in_currency * rec.quantity
                    )
                elif (
                    rec.quantity
                    and rec.move_is_return()
                    and any(
                        rec.stock_move_id.origin_returned_move_id.sudo().stock_valuation_layer_ids.mapped(
                            "value_in_currency"
                        )
                    )
                ):
                    # Like stock_account in company currency: a return comes back at the value it left with,
                    # from a customer or from a vendor.
                    rec.value_in_currency = rec.stock_move_id._get_origin_currency_price_unit() * rec.quantity
                elif rec.stock_move_id and rec.stock_move_id._is_returned(valued_type="in"):
                    rec.value_in_currency = (
                        rec.product_id.with_company(rec.company_id.id).standard_price_in_currency * rec.quantity
                    )
                elif rec.manual_currency_rate:
                    rec.value_in_currency = rec.value * rec.manual_currency_rate
                else:
                    rec.value_in_currency = rec.currency_id._convert(
                        from_amount=rec.value,
                        to_currency=rec.valuation_currency_id,
                        company=rec.company_id,
                        date=rec.create_date,
                    )
                if rec.quantity:
                    rec.unit_cost_in_currency = abs(rec.value_in_currency / rec.quantity)
                else:
                    rec.unit_cost_in_currency = False
            else:
                rec.value_in_currency = False
                rec.unit_cost_in_currency = False

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("cost_change_without_currency"):
            for vals in vals_list:
                if not vals.get("stock_move_id"):
                    vals["bypass_currency_valuation"] = True
        res = super().create(vals_list)
        res._update_currency_standard_price()
        return res

    def _is_price_difference(self):
        """Value-only layer a vendor bill adds on a received layer."""
        self.ensure_one()
        return bool(self.account_move_line_id and self.stock_valuation_layer_id and not self.quantity)

    def _split_currency_lines(self, line_commands):
        """Entry lines of a price difference with each currency on its own lines.

        The main lines keep the company currency and carry no valuation currency. The valuation
        currency goes on a pair of 0 balance lines, as purchase_stock does for its exchange
        difference lines, so its sign does not have to follow the sign of the company currency.
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id
        currency = self.valuation_currency_id
        main_lines = [command[2] for command in line_commands if not company_currency.is_zero(command[2]["balance"])]
        valuation_account = self.product_id.with_company(self.company_id).product_tmpl_id.get_product_accounts()[
            "stock_valuation"
        ]
        lines = []
        for vals in main_lines:
            vals.update({"currency_id": currency.id, "amount_currency": 0.0})
            lines.append((0, 0, vals))
        if currency.is_zero(self.value_in_currency):
            return lines
        for vals in main_lines:
            sign = 1 if vals["account_id"] == valuation_account.id else -1
            lines.append((0, 0, dict(vals, balance=0.0, amount_currency=sign * self.value_in_currency)))
        return lines

    def _get_bill_unit_price(self, aml):
        """Untaxed bill price after discount, in the product unit, as stock_account takes it."""
        return aml.product_uom_id._compute_price(aml._get_gross_unit_price(), self.product_id.uom_id)

    def _get_pdiff_value_in_currency(self, aml, quantity, unit_cost=None):
        """Price difference of a bill in the valuation currency on this received layer.

        Same terms stock_account uses in company currency: bill unit price against the layer unit
        cost, only for the quantity still on hand.
        """
        self.ensure_one()
        if unit_cost is None:
            unit_cost = self.value_in_currency / self.quantity
        return self.valuation_currency_id.round((self._get_bill_unit_price(aml) - unit_cost) * quantity)

    def _update_currency_standard_price(self):
        # Value-only layers that stock_account also spreads on the cost: landed costs and vendor bill price differences.
        for layer_id in self.filtered(
            lambda x: (x.stock_landed_cost_id or x._is_price_difference())
            and x.product_id.with_company(x.company_id).cost_method == "average"
            and x.value_in_currency
        ):
            # batch standard price computation avoid recompute quantity_svl at each iteration
            product = layer_id.product_id.with_company(layer_id.company_id)
            if not float_is_zero(product.quantity_svl, precision_rounding=product.uom_id.rounding):
                product.sudo().with_context(disable_auto_svl=True).standard_price_in_currency += (
                    layer_id.value_in_currency / product.quantity_svl
                )

    def _change_standard_price_in_currency_accounting_entries(self, old_costs):
        """Journal entry of a cost changed in the valuation currency: 0 in company currency.

        Same accounts and journal as `_change_standart_price_accounting_entries` uses for a
        cost changed in company currency.
        """
        move_vals_list = []
        for layer in self:
            product = layer.product_id
            if product.valuation != "real_time":
                continue
            accounts = product.product_tmpl_id.get_product_accounts()
            if not accounts.get("expense"):
                raise UserError(_("You must set a counterpart account on your product category."))
            if not accounts.get("stock_valuation"):
                raise UserError(
                    _(
                        "You don't have any stock valuation account defined on your product category. You must define one before processing this operation."
                    )
                )
            name = _(
                "%(user)s changed cost in %(currency)s from %(previous)s to %(new_cost)s - %(product)s",
                user=self.env.user.name,
                currency=layer.valuation_currency_id.name,
                previous=old_costs[product],
                new_cost=product.standard_price_in_currency,
                product=product.display_name,
            )
            line_vals = {
                "name": name,
                "debit": 0.0,
                "credit": 0.0,
                "currency_id": layer.valuation_currency_id.id,
                "product_id": product.id,
                "quantity": 0,
                "tax_ids": [],
            }
            move_vals_list.append(
                {
                    "journal_id": accounts["stock_journal"].id,
                    "company_id": layer.company_id.id,
                    "ref": product.default_code,
                    "stock_valuation_layer_ids": [(6, None, [layer.id])],
                    "move_type": "entry",
                    "line_ids": [
                        (
                            0,
                            0,
                            dict(
                                line_vals,
                                account_id=accounts["stock_valuation"].id,
                                amount_currency=layer.value_in_currency,
                            ),
                        ),
                        (
                            0,
                            0,
                            dict(
                                line_vals,
                                account_id=accounts["expense"].id,
                                amount_currency=-layer.value_in_currency,
                            ),
                        ),
                    ],
                }
            )
        moves = self.env["account.move"].sudo().create(move_vals_list)
        moves._post()
