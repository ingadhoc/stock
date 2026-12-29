from collections import defaultdict

from odoo import fields, models
from odoo.tools.float_utils import float_compare, float_is_zero


class StockMove(models.Model):
    _inherit = "stock.move"

    def _get_price_unit(self):
        # Esto modifica el precio moneda de la compañia basandose en el valor la cotizacoin
        # del dolar agregado en el picking.
        # TODO: pude fallar si los lotes de un mismo producto tiene diferentes costos
        self.ensure_one()
        price_units = super()._get_price_unit()
        if self.origin_returned_move_id and self.origin_returned_move_id.sudo().stock_valuation_layer_ids:
            # a return comes back at the value it left with, not at the purchase price
            return price_units
        for index in price_units.items():
            if (
                self.picking_id.currency_rate
                and self.purchase_line_id.order_id.currency_id == self.picking_id.valuation_currency_id
            ):
                # Use _get_gross_price_unit() so that UoM conversion (e.g. Box→Unit)
                # and discounts are already applied; then divide by currency_rate
                # to get the price in company currency per reference UoM.
                price_units[index[0]] = self.purchase_line_id._get_gross_price_unit() / self.picking_id.currency_rate
        return price_units

    def _account_entry_move(self, qty, description, svl_id, cost):
        am_vals_list = super()._account_entry_move(qty, description, svl_id, cost)
        layer = self.env["stock.valuation.layer"].browse(svl_id)
        if layer.valuation_currency_id:
            for am_vals in am_vals_list:
                if self._is_vendor_return_difference_entry(am_vals):
                    am_vals["line_ids"] = self._vendor_return_difference_lines(am_vals["line_ids"], layer, qty)
                    continue
                for line_id in am_vals["line_ids"]:
                    # 0 for native exchange difference lines: the main lines carry the amount
                    sign = self.company_id.currency_id.compare_amounts(line_id[2]["balance"], 0.0)
                    line_id[2].update(
                        {
                            "currency_id": layer.valuation_currency_id.id,
                            "amount_currency": abs(layer.value_in_currency) * sign,
                        }
                    )
        return am_vals_list

    def _is_vendor_return_difference_entry(self, am_vals):
        """purchase_stock adds this entry to a vendor return that leaves at another cost, with no layer of its own."""
        layer_ids = [svl_id for command in am_vals.get("stock_valuation_layer_ids", []) for svl_id in command[2]]
        return bool(self.purchase_line_id and layer_ids and not any(layer_ids))

    def _get_vendor_return_difference_in_currency(self, layer, qty):
        """Same difference purchase_stock books in company currency, with the layers' value in currency."""

        def unit_cost(svl):
            return svl.value_in_currency / svl.quantity if svl and svl.quantity else 0.0

        def first_layer(move):
            return move.stock_valuation_layer_ids.filtered(lambda svl: not svl.stock_valuation_layer_id)[:1]

        returned_move = self.origin_returned_move_id
        move_directions = self.env.context.get("move_directions")
        if move_directions:
            is_out_move = move_directions.get(self.id) and "out" in move_directions.get(self.id)
        else:
            is_out_move = self._is_out()
        if returned_move and is_out_move and self._is_returned(valued_type="out"):
            new_layer, old_layer = layer, first_layer(returned_move)
        elif returned_move and returned_move._is_out() and returned_move._is_returned(valued_type="out"):
            new_layer, old_layer = first_layer(returned_move), first_layer(returned_move.origin_returned_move_id)
        else:
            return 0.0
        if not (new_layer and old_layer):
            return 0.0
        return (unit_cost(new_layer) - unit_cost(old_layer)) * qty

    def _vendor_return_difference_lines(self, line_commands, layer, qty):
        """Lines of the vendor return difference entry with the difference in currency, not the whole return.

        The entry is between the expense and the stock input accounts. When the difference in currency
        has the opposite sign of the company currency one, it goes on a pair of 0 balance lines.
        """
        currency = layer.valuation_currency_id
        company = self.purchase_line_id.company_id
        stock_input = self.product_id.with_company(company).product_tmpl_id.get_product_accounts()["stock_input"]
        difference = self._get_vendor_return_difference_in_currency(layer, qty)
        lines = [command[2] for command in line_commands]
        amounts = [difference if vals["account_id"] == stock_input.id else -difference for vals in lines]
        same_sign = all(
            company.currency_id.compare_amounts(vals["balance"], 0.0) * currency.compare_amounts(amount, 0.0) >= 0
            for vals, amount in zip(lines, amounts)
        )
        for vals, amount in zip(lines, amounts):
            vals.update({"currency_id": currency.id, "amount_currency": amount if same_sign else 0.0})
        commands = [(0, 0, vals) for vals in lines]
        if not same_sign:
            commands += [
                (0, 0, dict(vals, balance=0.0, amount_currency=amount)) for vals, amount in zip(lines, amounts)
            ]
        return commands

    def product_price_update_before_done(self, forced_qty=None):
        super().product_price_update_before_done(forced_qty=forced_qty)
        # Actualizo tambien el costo en moneda
        tmpl_dict = defaultdict(lambda: 0.0)
        # adapt standard price on incomming moves if the product cost_method is 'average'
        std_price_update = {}
        for move in self.filtered(
            lambda move: move._is_in()
            and move.with_company(move.company_id).product_id.categ_id.valuation_currency_id
            and move.with_company(move.company_id).product_id.cost_method == "average"
        ):
            product_with_company = move.product_id.with_company(move.company_id)
            product_tot_qty_available = product_with_company.sudo().quantity_svl + tmpl_dict[move.product_id.id]
            rounding = product_with_company.uom_id.rounding

            valued_move_lines = move._get_in_move_lines()
            qty_done = 0
            for valued_move_line in valued_move_lines:
                qty_done += valued_move_line.product_uom_id._compute_quantity(
                    valued_move_line.qty_done, product_with_company.uom_id
                )

            qty = forced_qty or qty_done
            if float_is_zero(product_tot_qty_available, precision_rounding=rounding):
                new_std_price_in_currency = move._get_currency_price_unit(
                    default=product_with_company.standard_price_in_currency
                )
            elif float_is_zero(
                product_tot_qty_available + move.product_qty, precision_rounding=rounding
            ) or float_is_zero(product_tot_qty_available + qty, precision_rounding=rounding):
                new_std_price_in_currency = move._get_currency_price_unit(
                    default=product_with_company.standard_price_in_currency
                )
            else:
                # Get the standard price
                amount_unit = (
                    std_price_update.get((move.company_id.id, move.product_id.id))
                    or product_with_company.standard_price_in_currency
                )
                new_std_price_in_currency = (
                    (amount_unit * product_tot_qty_available)
                    + (move._get_currency_price_unit(default=amount_unit) * qty)
                ) / (product_tot_qty_available + qty)

            tmpl_dict[move.product_id.id] += qty_done
            # Write the standard price, as SUPERUSER_ID because a warehouse manager may not have the right to write on products
            product_with_company.with_context(disable_auto_svl=True).sudo().write(
                {"standard_price_in_currency": new_std_price_in_currency}
            )

            std_price_update[move.company_id.id, move.product_id.id] = new_std_price_in_currency
        # adapt standard price on incomming moves if the product cost_method is 'fifo'
        for move in self.filtered(
            lambda move: move.with_company(move.company_id).product_id.cost_method == "fifo"
            and float_is_zero(move.product_id.sudo().quantity_svl, precision_rounding=move.product_id.uom_id.rounding)
        ):
            product = move.product_id.with_company(move.company_id.id)
            product.with_context(disable_auto_svl=True).sudo().write(
                {
                    "standard_price_in_currency": move._get_currency_price_unit(
                        default=product.standard_price_in_currency
                    )
                }
            )

    def _get_currency_price_unit(self, default=0.0):
        """Returns the unit price from this stock move"""
        self.ensure_one()
        currency_id = self.company_id.currency_id
        if hasattr(self, "purchase_order_Line") and self.purchase_order_Line:
            currency_id = self.purchase_order_Line.currency_id
        if hasattr(self, "sale_line_id") and self.sale_line_id:
            currency_id = self.sale_line_id.currency_id

        po_line = self.purchase_line_id
        if po_line and po_line.order_id.currency_id == self.picking_id.valuation_currency_id:
            # Use the PO line price directly in secondary currency (with discount and
            # UoM-converted by _get_gross_price_unit), so the AVCO update is consistent with the SVL.
            price_unit = po_line._get_gross_price_unit()
        else:
            # PO line price with discount, like the layer, when it is in company currency
            amount = (
                po_line._get_gross_price_unit()
                if po_line and po_line.order_id.currency_id == self.company_id.currency_id
                else self.price_unit
            )
            if self.picking_id.currency_rate:
                # same manual rate the layer is valued with (manual_currency_rate)
                price_unit = amount * self.picking_id.currency_rate
            else:
                price_unit = currency_id._convert(
                    from_amount=amount,
                    to_currency=self.product_id.with_company(self.company_id.id).categ_id.valuation_currency_id,
                    company=self.company_id,
                    date=fields.date.today(),
                )
        precision = self.env["decimal.precision"].precision_get("Product Price")
        # If the move is a return, use the original move's price unit.
        if self.origin_returned_move_id and self.origin_returned_move_id.sudo().stock_valuation_layer_ids:
            return self._get_origin_currency_price_unit()
        # Like purchase_stock does in company currency, a purchase line price is used as is, even when it is zero.
        if (
            float_is_zero(price_unit, precision)
            and not self._should_force_price_unit()
            and self._should_ignore_pol_price()
        ):
            return default
        return price_unit

    def _get_origin_currency_price_unit(self):
        """Unit cost in valuation currency the returned move left or came in with, like _get_price_unit in company currency."""
        self.ensure_one()
        origin_move = self.origin_returned_move_id.sudo()
        layers = origin_move.stock_valuation_layer_ids
        # dropshipping create additional positive svl to make sure there is no impact on the stock valuation
        # We need to remove them from the computation of the price unit.
        if origin_move._is_dropshipped() or origin_move._is_dropshipped_returned():
            layers = layers.filtered(
                lambda l: float_compare(l.value, 0, precision_rounding=l.product_id.uom_id.rounding) <= 0
            )
        layers |= layers.stock_valuation_layer_ids
        quantity = sum(layers.mapped("quantity"))
        if float_is_zero(quantity, precision_rounding=self.product_id.uom_id.rounding):
            return 0
        return sum(layers.mapped("value_in_currency")) / quantity

    def _is_unpriced_receipt(self):
        """Incoming move without purchase line nor price: stock_account values it at the current cost."""
        self.ensure_one()
        return (
            not self.purchase_line_id
            and not self.origin_returned_move_id
            and float_is_zero(
                self.price_unit, precision_digits=self.env["decimal.precision"].precision_get("Product Price")
            )
            and not self._should_force_price_unit()
            and self._is_in()
        )
