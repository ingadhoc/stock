from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class productProduct(models.Model):
    _inherit = "product.product"

    valuation_currency_id = fields.Many2one(
        related="categ_id.valuation_currency_id",
    )
    standard_price_in_currency = fields.Float(
        "Cost in currency",
        company_dependent=True,
        groups="base.group_user",
        help="Cost of the product expressed in the secondary currency defined on the product category. Used for inventory valuation and cost calculations in that currency.",
    )

    def write(self, vals):
        if "standard_price_in_currency" not in vals or self.env.context.get("disable_auto_svl"):
            return super().write(vals)
        old_costs = {product: product.standard_price_in_currency for product in self}
        res = super().write(vals)
        self._change_standard_price_in_currency(old_costs)
        return res

    def _change_standard_price(self, new_price):
        # a cost change in company currency leaves the valuation currency as it is
        return super(productProduct, self.with_context(cost_change_without_currency=True))._change_standard_price(
            new_price
        )

    def _change_standard_price_in_currency(self, old_costs):
        """Layer and journal entry only in the valuation currency for a cost changed in that currency.

        Same terms as `_change_standard_price` in company currency: the layer takes the stock
        on hand to the new cost, and nothing is created without stock.
        """
        products = self.filtered(
            lambda p: p.valuation_currency_id
            and p.is_storable
            and p.cost_method in ("standard", "average")
            and not p.lot_valuated
        )
        if products.filtered(lambda p: p.valuation == "real_time") and not self.env["stock.valuation.layer"].has_access(
            "read"
        ):
            raise UserError(
                _(
                    "You cannot update the cost of a product in automated valuation as it leads to the creation of a journal entry, for which you don't have the access rights."
                )
            )
        price_digits = self.env["decimal.precision"].precision_get("Product Price")
        company = self.env.company
        layers_value = {
            product.id: value
            for product, value in self.env["stock.valuation.layer"]
            .sudo()
            ._read_group(
                [("product_id", "in", products.ids), ("company_id", "=", company.id)],
                ["product_id"],
                ["value_in_currency:sum"],
            )
        }
        layer_vals_list = []
        for product in products:
            old_cost = old_costs[product]
            new_cost = product.standard_price_in_currency
            if float_compare(old_cost, new_cost, precision_digits=price_digits) == 0:
                continue
            quantity_svl = product.sudo().quantity_svl
            if float_compare(quantity_svl, 0.0, precision_rounding=product.uom_id.rounding) <= 0:
                continue
            currency = product.valuation_currency_id
            value_in_currency = currency.round(new_cost * quantity_svl - layers_value.get(product.id, 0.0))
            if currency.is_zero(value_in_currency):
                continue
            layer_vals_list.append(
                {
                    "company_id": company.id,
                    "product_id": product.id,
                    "description": _(
                        "Product value in %(currency)s manually modified (from %(old_cost)s to %(new_cost)s)",
                        currency=currency.name,
                        old_cost=old_cost,
                        new_cost=new_cost,
                    ),
                    "value": 0.0,
                    "value_in_currency": value_in_currency,
                    "quantity": 0,
                }
            )
        layers = self.env["stock.valuation.layer"].sudo().create(layer_vals_list)
        layers.sudo(False)._change_standard_price_in_currency_accounting_entries(old_costs)
