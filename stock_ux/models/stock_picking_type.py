##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import fields, models


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    block_additional_quantity = fields.Boolean(
        string="Block additional quantity",
        help="Do not allow to confirm pickings with more quantity than the "
        "initial demand and also block pickings duplication",
        default=True,
    )
    block_picking_deletion = fields.Boolean(
        help="Do not allow to remove pickings",
        default=True,
    )
    block_manual_lines = fields.Boolean(
        string="Block force availability",
        help="Do not allow to confirm pickings with more quantity than the "
        "reserved one. This will only apply for moves where origin location "
        "is not of type 'supplier', 'customer', 'inventory', 'production'",
    )
    mail_template_id = fields.Many2one(
        "mail.template",
        "Email Template",
        domain=[("model", "=", "stock.picking")],
        help="If set an email will be sent to the customer after the picking"
        " related to this picking type has been validated.",
    )
    restrict_number_package = fields.Boolean(help="If true, the number of packages will be required before validation")
    number_of_packages = fields.Boolean(
        string="Calculate package number",
        help="When a picking of this type is validated, the number of packages will be computed"
        " according to the packages contained in the moves.",
    )
    auto_print_shipping_label = fields.Boolean(
        help="When a transfer of this type is validated, print the shipping label of its delivery: "
        "the Mercado Libre label if the sale has it, the dispatch label otherwise. "
        "The ZPL format needs a thermal label printer, such as a Zebra.",
    )
    shipping_label_format = fields.Selection(
        [("zpl", "ZPL"), ("pdf", "PDF")],
        default="zpl",
        required=True,
        help="Format of the shipping label. ZPL needs a thermal label printer, such as a Zebra.",
    )
