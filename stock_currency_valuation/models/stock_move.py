from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain


class StockMove(models.Model):
    _inherit = "stock.move"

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

    def _set_value(self, recompute_date=None, skip_check=False):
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
        # Same conditions as the core: those paths end in a replay, which values these
        # moves through this method and _correct_inventory_valuation.
        is_replay = (
            not recompute_date
            and not skip_check
            and any(m.is_in and m.remaining_qty != m._get_valued_qty() for m in self)
        ) or (recompute_date and any(m.remaining_qty != m._get_valued_qty() or m.is_out for m in self))
        # The amounts in currency are not set yet: the cost in currency follows them below.
        res = super(StockMove, self.with_context(skip_standard_price_in_currency=True))._set_value(
            recompute_date=recompute_date, skip_check=skip_check
        )
        if not is_replay:
            self._set_value_in_currency(std_price_in_currency_before)
            self._sync_entry_amount_currency()
        return res

    def _set_value_in_currency(self, std_price_in_currency_before):
        # Agrupado por compañía (no un set plano): el core recompute standard_price con
        # with_company(company) de cada move (ver stock_account._set_value), porque
        # self.env.company puede no coincidir con move.company_id (batch multi-compañía,
        # jobs automatizados). Mezclarlos filtraría/recomputaría con la compañía equivocada.
        products_to_recompute_by_company = defaultdict(set)

        # sudo: stock.valuation.adjustment.lines sólo es legible por
        # stock.group_stock_manager, pero este cómputo interno de valuación
        # corre para cualquier usuario que valide un move (p.ej. flujos de caja).
        landed_costs_by_move = self.sudo()._get_landed_cost()
        # Same moves stock_account_ux leaves out of the revaluation on invoicing.
        skip_migrated = self.env.context.get("skip_migrated_stock_revaluation")

        # FIFO: same bookkeeping as the core's _set_value. super() already took these
        # outgoing moves out of the stock, so the stack starts as before they left.
        fifo_qty_already_processed = defaultdict(float)
        for move in self:
            product = move.product_id.with_company(move.company_id)
            if move.is_out and product.cost_method == "fifo" and not product.lot_valuated:
                fifo_qty_already_processed[product.id] -= move._get_valued_qty()

        for move in self.sorted(key=lambda m: (m.date, m.id)):
            if skip_migrated and move.stock_valuation_migrated and (move.is_in or move.is_dropship):
                continue
            is_incoming = move.is_in or move.is_dropship
            # Goods received at zero still bring the average cost in currency down.
            if move.with_company(move.company_id).valuation_currency_id and (move.value or is_incoming):
                if is_incoming:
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

                std_price_in_currency = std_price_in_currency_before.get(move.product_id.id, 0)
                product = move.product_id.with_company(move.company_id)
                if move._is_out() and product.cost_method == "fifo" and not product.lot_valuated:
                    # The same layers the core consumes, at their own value in currency.
                    valued_qty = move._get_valued_qty()
                    move.value_in_currency = -product._get_fifo_value_in_currency(
                        valued_qty, stack_size_extra_qty=-fifo_qty_already_processed[product.id]
                    )
                    fifo_qty_already_processed[product.id] += valued_qty
                    # As the core: a FIFO delivery changes the cost of what is left.
                    products_to_recompute_by_company[move.company_id.id].add(product.id)
                elif move._is_out():
                    # OUT (entregas, devoluciones a proveedor, etc.): se valúan siempre al AVCO
                    # en moneda secundaria vigente, igual que el core los valúa al standard_price
                    # en moneda de compañía. Esto preserva el promedio. Negativo, como move.value.
                    # Nota: no se suma lc_value_in_currency acá — el core nunca incorpora
                    # landed costs a move.value en OUT (_get_value_from_extra sólo se usa
                    # para IN), así que sumarlo acá rompería la paridad y el invariante
                    # "OUT preserva el AVCO" (ver stock.landed.cost.picking_ids: un LC puede
                    # linkearse a un move OUT sin restricción de dirección).
                    move.value_in_currency = -move._get_valued_qty() * std_price_in_currency
                elif move._is_valued_from_return():
                    # A customer return, or a component of an unbuild order, comes back at
                    # the value it went out with, as the core does in company currency
                    # (_get_value_from_returns).
                    origin_move = move.origin_returned_move_id
                    origin_qty = origin_move._get_valued_qty()
                    base_value_in_currency = (
                        abs(origin_move.value_in_currency) * move._get_valued_qty() / origin_qty if origin_qty else 0
                    )
                    move.value_in_currency = base_value_in_currency + lc_value_in_currency
                elif not move.picking_id:
                    # Ajustes sin picking (inventario, scrap, producción): al AVCO vigente.
                    move.value_in_currency = move._get_valued_qty() * std_price_in_currency
                elif move._is_purchase_in_valuation_currency():
                    # The amount in currency is the purchase's own, from the bill or the
                    # order; a manual rate on the receipt only moves the company amount
                    # (see _get_value_from_quotation).
                    move.value_in_currency = move._get_purchase_value_in_currency(base_value) + lc_value_in_currency
                elif move.picking_id.currency_rate:
                    base_value_in_currency = base_value * move.picking_id.currency_rate
                    move.value_in_currency = base_value_in_currency + lc_value_in_currency
                else:
                    base_value_in_currency = move._get_purchase_value_in_currency(base_value)
                    if base_value_in_currency is None and std_price_in_currency and move._is_valued_at_cost():
                        # Back from a consumption location, for instance: at cost in both.
                        base_value_in_currency = move._get_valued_qty() * std_price_in_currency
                    if base_value_in_currency is None:
                        base_value_in_currency = move._convert_to_valuation_currency(base_value, move.date)
                    move.value_in_currency = base_value_in_currency + lc_value_in_currency

        # Recompute the standard price, con la compañía de cada move (no la ambiente)
        for company_id, product_ids in products_to_recompute_by_company.items():
            self.env["product.product"].with_context(skip_standard_price_in_currency=False).browse(
                product_ids
            ).with_company(company_id)._update_standard_price()

    def _get_layer_value_in_currency(self):
        """Value in currency of this incoming move as a FIFO layer.

        A receipt done before its category had a secondary currency holds none: it is
        converted at the rate of that receipt. A manual adjustment to zero is kept.
        """
        self.ensure_one()
        if self.value_in_currency or not self.value or self._get_manual_value_in_currency() is not None:
            return self.value_in_currency
        return self._convert_to_valuation_currency(self.value, self.date)

    def _is_valued_from_return(self):
        """Whether the core values this move from the outgoing move it returns: a delivery,
        or a component back from an unbuild order. A purchase order line goes first there
        (see ``_get_value_data``): goods sent back to the vendor and received again are
        valued as a purchase."""
        self.ensure_one()
        origin_move = self.origin_returned_move_id
        if self.purchase_line_id or not origin_move.is_out:
            return False
        # A component consumed before the category had a secondary currency holds no value
        # in it: back at the cost in force, not at zero.
        return bool(self.picking_id or origin_move.value_in_currency)

    def _get_production_value_in_currency(self):
        """Value in currency of a move produced by a manufacturing order, without landed
        costs, or ``None``. Twin of the core's ``_get_value_from_production``: this module
        does not depend on manufacturing, ``stock_currency_valuation_mrp`` answers it."""
        self.ensure_one()
        return None

    def _is_valued_at_cost(self):
        """Whether the company value of this incoming move is the cost of the product:
        none of the previous sources of ``_get_value_data`` values it."""
        self.ensure_one()
        quantity = self._get_valued_qty()
        return not any(
            get_value(quantity)["quantity"]
            for get_value in (
                self._get_value_from_account_move,
                self._get_value_from_production,
                self._get_value_from_quotation,
                self._get_value_from_returns,
                self._get_value_from_previous_company,
            )
        )

    def _create_account_move(self):
        account_moves = super()._create_account_move()
        self._sync_entry_amount_currency()
        return account_moves

    def _sync_entry_amount_currency(self):
        """The entry of a move to or from a location with its own valuation account
        (``_get_account_move_line_vals``) carries the move's value in currency on its stock
        valuation line, with the sign of its balance, as the landed cost entry does. The
        other line stays as the core builds it.

        Done after the fact: the core books that entry once the move is valued, and later
        moves it on the balance only (``_update_accounting_entries``, inside ``_set_value``,
        before the value in currency is recomputed).

        The cost of goods sold of their invoices follows too.
        """
        for move in self.filtered("account_move_id"):
            currency = move.with_company(move.company_id).valuation_currency_id
            if not (currency and move.value):
                continue
            ratio = move.value_in_currency / move.value
            stock_account = move.product_id._get_product_accounts()["stock_valuation"]
            lines = move.account_move_id.line_ids.filtered(
                lambda line, move=move: line.stock_move_id == move and line.account_id == stock_account
            )
            for line in lines:
                amount_currency = currency.round(line.balance * ratio) if ratio > 0 else 0.0
                if line.currency_id != currency or line.amount_currency != amount_currency:
                    # The balance goes along: alone, the amount in currency recomputes it
                    # at the rate of the date.
                    line.with_context(check_move_validity=False).write(
                        {"currency_id": currency.id, "amount_currency": amount_currency, "balance": line.balance}
                    )
        valued_moves = self.filtered(lambda move: move.with_company(move.company_id).valuation_currency_id)
        # Cached empty when the core has just created the lines (no cost when invoiced).
        valued_moves.invalidate_recordset(["cogs_aml_ids"])
        valued_moves.cogs_aml_ids.cogs_origin_id._sync_cogs_amount_currency()

    def _convert_to_valuation_currency(self, amount, date):
        # The valuation currency is company-dependent: resolved off the move's own company,
        # not the ambient one, which can be another company under account_multicompany_ux.
        self.ensure_one()
        move = self.with_company(self.company_id)
        return move.company_id.currency_id._convert(
            from_amount=amount,
            to_currency=move.valuation_currency_id,
            company=move.company_id,
            date=date,
        )

    def _is_purchase_in_valuation_currency(self):
        """Whether the move comes from a purchase order in its valuation currency."""
        self.ensure_one()
        currency = self.with_company(self.company_id).valuation_currency_id
        return bool(currency and self.purchase_line_id.order_id.currency_id == currency)

    def _get_value_from_quotation(self, quantity):
        """A purchase in the valuation currency with a manual rate on the receipt takes its
        company amount from that rate while it is not billed, as in 18: USD 1.000 at 40 is
        40.000. The core converts at the move date instead. Once billed, the bill rules
        (``_get_value_from_account_move`` comes first in ``_get_value_data``)."""
        data = super()._get_value_from_quotation(quantity)
        rate = self.picking_id.currency_rate
        if not (data["quantity"] and rate and self.purchase_line_id and self._is_purchase_in_valuation_currency()):
            return data
        value = self._get_purchase_price_unit_in_order_currency() * self._get_cost_ratio(data["quantity"]) / rate
        data["value"] = value
        data["description"] = self.env._(
            "%(value)s for %(quantity)s %(unit)s from %(quotation)s (not billed, at the receipt rate %(rate)s)",
            value=self.company_currency_id.format(data["value"]),
            quantity=data["quantity"],
            unit=self.product_id.uom_id.name,
            quotation=self.purchase_line_id.order_id.display_name,
            rate=self.picking_id.inverse_currency_rate,
        )
        return data

    def _get_purchase_value_in_currency(self, base_value, quantity=None):
        """Value in the secondary currency of a purchase receipt without manual rate, or
        ``None`` when the move has no purchase line.

        Mirror of the core's ``_get_value_from_account_move`` and
        ``_get_value_from_quotation``, with the same split between the billed and the not
        billed quantity:

        - billed, every bill in the valuation currency: the amount of the bills;
        - billed, order in the valuation currency: the order's price, while the company
          currency amount comes from the bill;
        - billed, otherwise: the bill's company currency amount at the bill date;
        - not billed: the order's price if the order is in the valuation currency, or the
          company currency amount at the move date. Goods sent back to the vendor and
          received again take the rate of the original receipt.

        ``quantity`` is for a move with no valued quantity of its own (the receipt of a
        subcontracted product).
        """
        self.ensure_one()
        line = self.purchase_line_id
        if not line:
            return None
        currency = self.with_company(self.company_id).valuation_currency_id
        order_in_currency = line.order_id.currency_id == currency
        quantity = self._get_valued_qty() if quantity is None else quantity
        billed = self._get_value_from_account_move(quantity)
        billed_qty, billed_value = billed["quantity"], billed["value"]
        value = 0.0
        if billed_qty:
            bills = line.invoice_lines.filtered(lambda aml: aml.move_id.state == "posted")
            if all(aml.currency_id == currency for aml in bills):
                sign = {"in_invoice": 1, "in_refund": -1}
                value_in_company_currency = sum(
                    sign.get(aml.move_type, 0) * self._get_value_from_bill(aml) for aml in bills
                )
                value_in_bill_currency = sum(
                    sign.get(aml.move_type, 0) * self._get_value_from_bill(aml) * aml.currency_rate for aml in bills
                )
                if value_in_company_currency:
                    value += billed_value * value_in_bill_currency / value_in_company_currency
            elif order_in_currency:
                value += billed_qty * self._get_purchase_price_unit_in_order_currency()
            else:
                bill_date = max(bills.move_id.mapped(lambda bill: bill.invoice_date or bill.date))
                value += self._convert_to_valuation_currency(billed_value, bill_date)
        not_billed_qty = quantity - billed_qty
        if not_billed_qty > 0:
            if order_in_currency:
                value += not_billed_qty * self._get_purchase_price_unit_in_order_currency()
            else:
                not_billed_value = base_value - billed_value
                original_rate = self._get_original_receipt_rate()
                if original_rate is None:
                    value += self._convert_to_valuation_currency(not_billed_value, self.date)
                else:
                    value += not_billed_value * original_rate
        return currency.round(value)

    def _get_original_receipt_rate(self):
        """Rate the original receipt was valued at, when this move receives again what was
        sent back to the vendor, or ``None``. Manual values and landed costs are left out,
        as the company value of this move is the purchase's."""
        self.ensure_one()
        vendor_return = self.origin_returned_move_id
        receipt = vendor_return.origin_returned_move_id
        if not vendor_return.is_out or not receipt.is_in or not receipt.purchase_line_id:
            return None
        if receipt.picking_id.currency_rate:
            return receipt.picking_id.currency_rate
        value = receipt._get_value_data(ignore_manual_update=True, add_extra_value=False)["value"]
        return receipt._get_purchase_value_in_currency(value) / value if value else None

    def _get_purchase_price_unit_in_order_currency(self):
        """``purchase.order.line._get_stock_move_price_unit`` without the conversion to the
        company currency."""
        self.ensure_one()
        line = self.purchase_line_id
        price_unit = line.price_unit_discounted
        if line.tax_ids:
            qty = line.product_qty or 1
            price_unit = (
                line.tax_ids.compute_all(
                    price_unit,
                    currency=line.order_id.currency_id,
                    quantity=qty,
                    product=line.product_id,
                    partner=line.order_id.partner_id,
                    rounding_method="round_globally",
                )["total_void"]
                / qty
            )
        if line.uom_id != line.product_id.uom_id:
            price_unit = price_unit / line.uom_id.factor * line.product_id.uom_id.factor
        return price_unit
