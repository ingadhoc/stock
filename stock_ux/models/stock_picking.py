# flake8: noqa
##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError
from odoo.addons.web.controllers.utils import clean_action

# Odumbo attaches the Mercado Libre label with these names, in PDF and in ZPL.
MELI_LABEL_NAMES = {
    "pdf": "Etiqueta MercadoLibre %",
    "zpl": "Etiqueta ZPL MercadoLibre %",
}
SHIPPING_LABEL_REPORTS = {
    (True, "pdf"): "stock_ux.action_report_meli_label_pdf",
    (True, "zpl"): "stock_ux.action_report_meli_label_zpl",
    (False, "pdf"): "stock_ux.action_custom_label_transfer_template_view_pdf",
    (False, "zpl"): "stock_ux.action_custom_label_transfer_template_zpl",
}


class StockPicking(models.Model):
    _inherit = "stock.picking"

    block_manual_lines = fields.Boolean(
        related="picking_type_id.block_manual_lines",
    )
    observations = fields.Html()

    # Agregamos para poder modificar dominio del boton button_validate
    operation_type_additional_quantities = fields.Boolean(related="picking_type_id.block_additional_quantity")

    number_of_packages = fields.Integer(
        string="Number of Packages",
        copy=False,
    )
    meli_label_available = fields.Boolean(
        compute="_compute_meli_label_available",
        help="Technical field: the sale of this transfer has the Mercado Libre label attached.",
    )

    def button_validate(self):
        """
        We make checks before calling transfer
        """

        # We compute number of packages according to packages_count
        for picking in self.filtered("picking_type_id.number_of_packages"):
            picking.number_of_packages = picking.packages_count

        # Check number of packages restriction
        restricted_pickings = self.filtered(
            lambda x: (
                x.picking_type_id.code == "outgoing"
                and x.picking_type_id.restrict_number_package
                and not x.number_of_packages
            )
        )
        if restricted_pickings:
            raise UserError(
                _(
                    "Set the number of packages of these transfers: %s",
                    ", ".join(restricted_pickings.mapped("name")),
                )
            )

        return super().button_validate()

    @api.ondelete(at_uninstall=False)
    def _check_block_picking_deletion(self):
        """
        To avoid errors we block deletion of pickings in other state than
        draft or cancel
        """
        if self.pool.uninstalling_modules:
            return
        not_del_pickings = self.filtered(
            lambda x: x.picking_type_id.block_picking_deletion or x.state not in ("draft", "cancel")
        )
        if not_del_pickings:
            raise ValidationError(
                _(
                    'You can not delete this pickings because "Block picking '
                    'deletion" is enable on the picking type/s "%s" '
                    "or the state of the picking is not draft or cancel.\n"
                    "Picking Ids: %s"
                )
                % (
                    ",".join(not_del_pickings.mapped("picking_type_id.name")),
                    not_del_pickings.ids,
                )
            )

    def copy(self, default=None):
        for picking in self:
            if not default and picking.picking_type_id.block_additional_quantity:
                raise UserError(
                    _(
                        'You can not duplicate a Picking because "Block Additional Quantity" is enabled on the picking type "%(name)s"'
                    )
                    % {"name": picking.picking_type_id.name}
                )
        return super().copy(default=default)

    @api.onchange("location_dest_id")
    def change_location_dest(self):
        # we only change moves locations if picking in draft
        if self.state == "draft":
            self.move_ids.update({"location_dest_id": self.location_dest_id.id})

    def _send_confirmation_email(self):
        for rec in self:
            if rec.picking_type_id.mail_template_id:
                try:
                    rec.with_context(
                        email_notification_force_header=True,
                        email_notification_force_footer=True,
                    ).message_post_with_source(rec.picking_type_id.mail_template_id)
                except Exception as error:
                    title = _("ERROR: Picking was not sent via email")
                    rec.message_post(
                        body="<br/><br/>".join(
                            [
                                "<b>" + title + "</b>",
                                _("Please check the email template associated with the picking type."),
                                "<code>" + str(error) + "</code>",
                            ]
                        ),
                        body_is_html=True,
                    )
            else:
                super(StockPicking, self)._send_confirmation_email()

    def new_force_availability(self):
        self.action_assign()
        for rec in self.mapped("move_ids").filtered(lambda m: m.state not in ["cancel", "done"]):
            # this two could go together but we keep similar to odoo sm._quantity_done_set
            if not rec.move_line_ids:
                rec.quantity = rec.product_uom_qty
            elif len(rec.move_line_ids) == 1:
                rec.quantity = rec.product_uom_qty
            else:
                for line in rec.move_line_ids:
                    line.quantity = line.quantity_product_uom

    @api.onchange("number_of_packages")
    def _check_number_of_packages(self):
        """
        To avoid errors when trying to render a template with a large number of packages
        """
        if self.number_of_packages > 100:
            return {
                "warning": {
                    "title": "High Number of Packages",
                    "message": "Be careful about the number of packages you are trying to insert. "
                    "It may cause an error when trying to render the 'Shipping Label' template",
                }
            }

    def write(self, vals):
        """
        Overrides the default write method to restrict changing the 'picking_type_id' field
        for users belonging to the 'group_restrict_edit_picking_type' group. If a user in this
        group attempts to modify the 'picking_type_id' of a picking that already has a value set,
        a UserError is raised to prevent the operation. Otherwise, proceeds with the standard
        write operation.

        :param vals: Dictionary of field values to update.
        :raises UserError: If a restricted user tries to change the 'picking_type_id' after it has been set.
        :return: Result of the superclass write method.
        """

        if "picking_type_id" in vals:
            user = self.env.user
            if user.has_group("stock_ux.group_restrict_edit_picking_type"):
                for picking in self:
                    if picking.picking_type_id:
                        raise UserError(
                            _(
                                "You cannot change the Operation Type once it has been set. "
                                "This action is restricted for your user. "
                                "Please contact your Inventory Manager if you need to perform this operation."
                            )
                        )
        return super().write(vals)

    def _search_meli_label_attachments(self, name_pattern):
        # Odumbo attaches the label to the first transfer of the sale only, so it is searched on all of them.
        return self.env["ir.attachment"].search(
            [
                ("res_model", "=", "stock.picking"),
                ("res_id", "in", (self | self.sale_id.picking_ids).ids),
                ("name", "=ilike", name_pattern),
            ],
            order="id desc",
        )

    @api.depends("sale_id")
    def _compute_meli_label_available(self):
        attachments = self._search_meli_label_attachments("Etiqueta%MercadoLibre %")
        for picking in self:
            pickings = picking.sale_id.picking_ids or picking
            picking.meli_label_available = any(att.res_id in pickings.ids for att in attachments)

    def _get_meli_label_attachments(self, label_format):
        """Return the latest Mercado Libre label of each sale, in 'pdf' or 'zpl'."""
        attachments = self._search_meli_label_attachments(MELI_LABEL_NAMES[label_format])
        labels = self.env["ir.attachment"]
        for picking in self:
            pickings = picking.sale_id.picking_ids or picking
            labels |= attachments.filtered(lambda att: att.res_id in pickings.ids)[:1]
        return labels

    def _get_shipping_label_pickings(self):
        """The label goes on the delivery: on a pick or a pack, it is the one of the delivery that follows."""
        res = self.env["stock.picking"]
        for picking in self:
            deliveries = picking.filtered(lambda p: p.picking_type_code == "outgoing")
            seen = picking
            next_pickings = picking._get_next_transfers() - seen
            while not deliveries and next_pickings:
                deliveries = next_pickings.filtered(
                    lambda p: p.picking_type_code == "outgoing" and p.state not in ("done", "cancel")
                )
                seen |= next_pickings
                next_pickings = next_pickings._get_next_transfers() - seen
            res |= deliveries or picking
        return res

    def _get_shipping_label_actions(self, label_format):
        """Report actions of the shipping label: the Mercado Libre one if the sale has it, the dispatch one otherwise."""
        pickings = self._get_shipping_label_pickings()
        by_report = pickings.grouped(
            lambda p: self.env.ref(SHIPPING_LABEL_REPORTS[p.meli_label_available, label_format])
        )
        return [
            clean_action(report.report_action(report_pickings.ids, config=False), self.env)
            for report, report_pickings in by_report.items()
        ]

    def _print_shipping_label(self, label_format):
        actions = self._get_shipping_label_actions(label_format)
        if not actions:
            return False
        if len(actions) == 1:
            return actions[0]
        return {"type": "ir.actions.client", "tag": "do_multi_print", "params": {"reports": actions}}

    def action_print_shipping_label_pdf(self):
        return self._print_shipping_label("pdf")

    def action_print_shipping_label_zpl(self):
        return self._print_shipping_label("zpl")

    def _get_autoprint_report_actions(self):
        report_actions = super()._get_autoprint_report_actions()
        to_print = self.filtered("picking_type_id.auto_print_shipping_label")
        for label_format, pickings in to_print.grouped(lambda p: p.picking_type_id.shipping_label_format).items():
            report_actions += pickings._get_shipping_label_actions(label_format)
        return report_actions
