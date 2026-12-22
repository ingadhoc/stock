from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain


class StockMove(models.Model):
    _inherit = "stock.move"

<<<<<<< 6287a4b9f910cb7cf0f4133ea531b891430da39f
    valuation_currency_id = fields.Many2one(
        related="product_id.valuation_currency_id",
    )
    value_in_currency = fields.Monetary(
        "Currency Value",
        currency_field="valuation_currency_id",
        help="The current value of the move. It's zero if the move is not valued.",
    )
    value_manual_in_currency = fields.Monetary(
        "Currency Manual Value",
        currency_field="valuation_currency_id",
        compute="_compute_value_manual",
        inverse="_inverse_value_in_currency_manual",
    )
    standard_price_in_currency = fields.Float(
        compute="_compute_standard_price_in_currency",
    )
||||||| 65d81a7d49893348ff0ce8e8b658a968ee8fd9bf
    def _get_price_unit(self):
        # Esto modifica el precio moneda de la compañia basandose en el valor la cotizacoin
        # del dolar agregado en el picking.
        # TODO: pude fallar si los lotes de un mismo producto tiene diferentes costos
        self.ensure_one()
        price_units = super()._get_price_unit()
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
=======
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
>>>>>>> 025a090f54faeb6a5b858ef48afeba6fac86bb24

    @api.depends("product_id.standard_price_in_currency")
    def _compute_standard_price_in_currency(self):
        for move in self:
            move.standard_price_in_currency = move.product_id.with_company(move.company_id).standard_price_in_currency

    def _inverse_value_in_currency_manual(self):
        for move in self:
            if move.value_manual_in_currency == move.value_in_currency:
                continue
            self.env["product.value"].create(
                {
                    "move_id": move.id,
                    "value_in_currency": move.value_manual_in_currency,
                    "company_id": move.company_id.id,
                }
            )

    def _compute_value_manual(self):
        super()._compute_value_manual()
        for move in self:
            move.value_manual_in_currency = move.value_in_currency

<<<<<<< 6287a4b9f910cb7cf0f4133ea531b891430da39f
    def _get_inventory_value_in_currency(self):
        """What the move contributes to the inventory valuation IN THE SECONDARY currency.

        Twin of ``stock.move._get_inventory_value``, which answers the same in company
        currency. Single home of the criterion, so the wizard that books selected moves
        and the report's breakdown of the variation measure the same thing instead of each
        deciding on its own.

        It is ``value_in_currency`` and not a recomputation on purpose: that field already
        holds the move's valuation in force, manual adjustments included (see
        ``_get_manual_value_in_currency``). Recomputing here would ignore a correction the
        user made by hand. A move whose category has no secondary currency contributes
        zero, which is what the field holds.
        """
        self.ensure_one()
        return self.value_in_currency

    def _get_manual_value_in_currency(self, at_date=None):
        """Manual override of this move's value in the secondary currency, or ``None``.

        Mirror of the core's ``_get_manual_value``, which does the same for the company
        currency: same lookup —the move's most recent ``product.value``— reading the other
        amount off it. ``None`` and not ``0`` marks "no adjustment", so an explicit zero
        (a manual correction down to nothing) is honoured instead of being read as absence.
        """
        self.ensure_one()
        domain = Domain([("move_id", "=", self.id)])
        if at_date:
            domain &= Domain([("date", "<=", at_date)])
        adjustment = self.env["product.value"].sudo().search(domain, order="date desc, id desc", limit=1)
        return adjustment.value_in_currency if adjustment else None

    def _is_valued_from_foreign_quotation(self):
        """Whether the core values this move from a purchase order in the valuation currency,
        with no vendor bill yet.

        Then the company currency value is the order amount converted at the rate of the
        move date (see purchase_stock ``_get_value_from_quotation``), not at the rate of the
        receipt. Applying the receipt rate to it would mix two rates: the value in currency
        has to undo the same conversion instead, which gives back the order amount. Once the
        bill is posted, the value comes from it and the receipt rate applies again.

        An order in a third currency keeps the rate typed on the receipt: undoing the
        conversion would not give back the order amount there, only drop that rate.
        """
        self.ensure_one()
        # purchase_stock is not a dependency of this module.
        if "purchase_line_id" not in self._fields:
            return False
        order = self.purchase_line_id.order_id
||||||| 65d81a7d49893348ff0ce8e8b658a968ee8fd9bf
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
            layers = self.origin_returned_move_id.sudo().stock_valuation_layer_ids
            # dropshipping create additional positive svl to make sure there is no impact on the stock valuation
            # We need to remove them from the computation of the price unit.
            if (
                self.origin_returned_move_id._is_dropshipped()
                or self.origin_returned_move_id._is_dropshipped_returned()
            ):
                layers = layers.filtered(
                    lambda l: float_compare(l.value, 0, precision_rounding=l.product_id.uom_id.rounding) <= 0
                )
            layers |= layers.stock_valuation_layer_ids
            quantity = sum(layers.mapped("quantity"))
            return (
                sum(layers.mapped("value_in_currency")) / quantity
                if not float_is_zero(quantity, precision_rounding=layers.uom_id.rounding)
                else 0
            )
        # Like purchase_stock does in company currency, a purchase line price is used as is, even when it is zero.
=======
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
>>>>>>> 025a090f54faeb6a5b858ef48afeba6fac86bb24
        if (
            not order
            or order.currency_id == self.company_id.currency_id
            or order.currency_id != self.with_company(self.company_id).valuation_currency_id
        ):
            return False
        return not self._get_value_from_account_move(self._get_valued_qty())["quantity"]

<<<<<<< 6287a4b9f910cb7cf0f4133ea531b891430da39f
    def _convert_to_valuation_currency(self, amount):
        """Convert an amount in company currency of this incoming move to the valuation
        currency, at the rate its receipt is valued at.

        That is the manual rate typed on the receipt, unless the core values the move from a
        purchase order in the valuation currency (see ``_is_valued_from_foreign_quotation``).
        Otherwise, the rate of the move date.
        """
||||||| 65d81a7d49893348ff0ce8e8b658a968ee8fd9bf
    def _is_unpriced_receipt(self):
        """Incoming move without purchase line nor price: stock_account values it at the current cost."""
=======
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
>>>>>>> 025a090f54faeb6a5b858ef48afeba6fac86bb24
        self.ensure_one()
        if self.picking_id.currency_rate and not self._is_valued_from_foreign_quotation():
            return amount * self.picking_id.currency_rate
        # ``valuation_currency_id`` comes from the product category and is company-dependent:
        # resolved off the move's own company, not the ambient one, which can be another
        # company entirely under account_multicompany_ux.
        return self.company_id.currency_id._convert(
            from_amount=amount,
            to_currency=self.with_company(self.company_id).valuation_currency_id,
            company=self.company_id,
            date=self.date,
        )

    def _get_layer_value_in_currency(self):
        """Value in currency of this incoming move as a FIFO layer.

        A receipt done before its category had a secondary currency holds none: it is
        converted at the rate of that receipt. A manual adjustment to zero is kept.
        """
        self.ensure_one()
        if self.value_in_currency or not self.value or self._get_manual_value_in_currency() is not None:
            return self.value_in_currency
        return self._convert_to_valuation_currency(self.value)

    def _is_valued_from_customer_return(self):
        """Whether the core values this move from the delivery it returns. A purchase order
        line goes first there (see ``_get_value_data``): goods sent back to the vendor and
        received again are valued as a purchase."""
        self.ensure_one()
        # purchase_stock is not a dependency of this module.
        if "purchase_line_id" in self._fields and self.purchase_line_id:
            return False
        return self.origin_returned_move_id.is_out

    def _get_production_value_in_currency(self):
        """Value in currency of a move produced by a manufacturing order, or ``None``.

        Twin of the core's ``_get_value_from_production``, which values the finished product
        from what the order consumed. The base module knows nothing about manufacturing:
        ``stock_currency_valuation_mrp`` answers it.
        """
        self.ensure_one()
        return None

    def _set_value(self, correction_quantity=None):
        # AVCO en moneda secundaria ANTES de que super() dispare _update_standard_price.
        # Los OUT (con o sin picking) y los ajustes de entrada sin picking valúan
        # value_in_currency a este AVCO; capturamos el valor previo para que, si ese
        # mismo recálculo dispara _update_standard_price, no se use el promedio ya
        # degradado por este move.
        std_price_in_currency_before = {
            move.product_id.id: move.product_id.with_company(move.company_id).standard_price_in_currency
            for move in self
            if move.with_company(move.company_id).valuation_currency_id
        }
        super()._set_value(correction_quantity=correction_quantity)
        # Agrupado por compañía (no un set plano): el core recompute standard_price con
        # with_company(company) de cada move (ver stock_account._set_value), porque
        # self.env.company puede no coincidir con move.company_id (batch multi-compañía,
        # jobs automatizados). Mezclarlos filtraría/recomputaría con la compañía equivocada.
        products_to_recompute_by_company = defaultdict(set)
        fifo_qty_processed = defaultdict(float)

        # sudo: stock.valuation.adjustment.lines sólo es legible por
        # stock.group_stock_manager, pero este cómputo interno de valuación
        # corre para cualquier usuario que valide un move (p.ej. flujos de caja).
        landed_costs_by_move = self.sudo()._get_landed_cost()

        for move in self:
            if move.with_company(move.company_id).valuation_currency_id and move.value:
                if move.is_dropship or move.is_in:
                    products_to_recompute_by_company[move.company_id.id].add(move.product_id.id)

                lcs = landed_costs_by_move.get(move, self.env["stock.valuation.adjustment.lines"])
                lc_value = sum(lcs.mapped("additional_landed_cost"))
                lc_value_in_currency = sum(lcs.mapped("additional_landed_cost_in_currency"))
                base_value = move.value - lc_value

                # Un ajuste manual del importe en moneda tiene PRIORIDAD sobre el cálculo,
                # igual que en el core el _get_manual_value la tiene sobre factura,
                # cotización y costo (ver stock.move._get_value_data). Sin esto el campo
                # que el diálogo "Adjust Valuation" expone como "New Value in Currency"
                # escribía un registro que nadie leía: acá abajo value_in_currency se
                # recalculaba siempre desde el AVCO o la cotización del remito.
                manual_value_in_currency = move._get_manual_value_in_currency()
                if manual_value_in_currency is not None:
                    move.value_in_currency = manual_value_in_currency
                    continue

                # A produced move is valued from what its order consumed, as the core does.
                production_value_in_currency = None if move._is_out() else move._get_production_value_in_currency()
                if production_value_in_currency is not None:
                    move.value_in_currency = production_value_in_currency + lc_value_in_currency
                    continue

                # move.is_out es un campo stored que sólo se recomputa con state=='done',
                # pero _set_value() de los OUT corre ANTES de que action_done marque ese
                # estado (ver core: `moves_out = self.filtered(lambda m: m._is_out())`,
                # usa el método, no el campo). Por eso acá también usamos el método.
                if move._is_out() or not move.picking_id:
                    # OUT (entregas, devoluciones a proveedor, etc.) y ajustes sin picking
                    # (inventario, scrap, producción): se valúan siempre al AVCO en moneda
                    # secundaria vigente (standard_price_in_currency previo a este move),
                    # igual que el core los valúa al standard_price en moneda de compañía.
                    # Esto preserva el promedio. Magnitud positiva, en línea con la
                    # convención de signo de move.value.
                    # Nota: no se suma lc_value_in_currency acá — el core nunca incorpora
                    # landed costs a move.value en OUT (_get_value_from_extra sólo se usa
                    # para IN), así que sumarlo acá rompería la paridad y el invariante
                    # "OUT preserva el AVCO" (ver stock.landed.cost.picking_ids: un LC puede
                    # linkearse a un move OUT sin restricción de dirección).
                    product = move.product_id.with_company(move.company_id)
                    if move._is_out() and product.cost_method == "fifo":
                        # FIFO consumes the same layers as the core, at their own value in
                        # currency, and a quantity correction scales the value like the core does.
                        previous_qty = correction_quantity and move._quantity_sml() - correction_quantity
                        if previous_qty:
                            move.value_in_currency += correction_quantity / previous_qty * move.value_in_currency
                            continue
                        valued_qty = move._get_valued_qty()
                        move.value_in_currency = product.with_context(
                            fifo_qty_already_processed=fifo_qty_processed[product.id]
                        )._run_fifo_in_currency(valued_qty)
                        fifo_qty_processed[product.id] += valued_qty
                        continue
                    std_price_in_currency = std_price_in_currency_before.get(move.product_id.id, 0)
                    base_value_in_currency = move._get_valued_qty() * std_price_in_currency
                    move.value_in_currency = base_value_in_currency
                elif move._is_valued_from_customer_return():
                    # A customer return comes back at the value it went out with, as the
                    # core does in company currency (_get_value_from_returns).
                    origin_move = move.origin_returned_move_id
                    origin_qty = origin_move._get_valued_qty()
                    base_value_in_currency = (
                        origin_move.value_in_currency * move._get_valued_qty() / origin_qty if origin_qty else 0
                    )
                    move.value_in_currency = base_value_in_currency + lc_value_in_currency
                else:
                    move.value_in_currency = move._convert_to_valuation_currency(base_value) + lc_value_in_currency

        # Recompute the standard price, con la compañía de cada move (no la ambiente)
        for company_id, product_ids in products_to_recompute_by_company.items():
            self.env["product.product"].browse(product_ids).with_company(company_id)._update_standard_price()
