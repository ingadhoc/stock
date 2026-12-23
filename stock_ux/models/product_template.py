##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import _, api, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model
    def _add_missing_default_values(self, values):
        # Inventory > Products defaults is_storable to True, which skips compute_is_storable
        values = super()._add_missing_default_values(values)
        if values.get("type") != "consu":
            values.pop("is_storable", None)
        return values

    @api.model
    def get_import_templates(self):
        if self.env.context.get("stock_product_template"):
            return [
                {
                    "label": _("Import Template for Products"),
                    "template": "/stock_ux/static/xls/product_template.xlsx",
                }
            ]
        return super().get_import_templates()

    def action_view_stock_move(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("stock.stock_move_action")
        action["domain"] = [("product_id.product_tmpl_id", "in", self.ids)]
        action["context"] = {"default_product_id": self.product_variant_id.id}
        # With several variants the domain already covers them all
        if self.product_variant_count == 1:
            action["context"]["search_default_product_id"] = self.product_variant_id.id
        return action
