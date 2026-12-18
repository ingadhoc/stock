##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

PDF_LABEL = b"%PDF-1.4 meli label"
ZPL_LABEL = b"^XA^FDmeli label^FS^XZ"


@tagged("post_install", "-at_install")
class TestShippingLabel(TransactionCase):
    """The shipping label of a delivery is the Mercado Libre one when Odumbo attached it to the sale,
    and the dispatch label otherwise; it can print itself when the transfer is validated."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.warehouse.delivery_steps = "pick_ship"
        cls.product = cls.env["product.product"].create({"name": "Label Product", "is_storable": True})
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.warehouse.lot_stock_id, 10)
        partner = cls.env["res.partner"].create({"name": "Meli Buyer"})
        cls.sale = cls.env["sale.order"].create(
            {
                "partner_id": partner.id,
                "warehouse_id": cls.warehouse.id,
                "order_line": [(0, 0, {"product_id": cls.product.id, "product_uom_qty": 1})],
            }
        )
        cls.sale.action_confirm()
        # In two steps the delivery is created when the pick is validated.
        cls.pick = cls.sale.picking_ids

    def _attach_meli_labels(self, picking):
        # Same names and mimetypes Odumbo uses.
        self.env["ir.attachment"].create(
            [
                {
                    "name": "Etiqueta MercadoLibre 4455.pdf",
                    "mimetype": "application/pdf",
                    "raw": PDF_LABEL,
                    "res_model": "stock.picking",
                    "res_id": picking.id,
                },
                {
                    "name": "Etiqueta ZPL MercadoLibre 4455.txt",
                    "mimetype": "text/plain",
                    "raw": ZPL_LABEL,
                    "res_model": "stock.picking",
                    "res_id": picking.id,
                },
            ]
        )
        self.env.invalidate_all()

    def _validate_pick(self):
        self.pick.action_assign()
        self.pick.move_ids.write({"quantity": 1, "picked": True})
        res = self.pick.button_validate()
        out = self.sale.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")
        self.assertEqual(len(out), 1)
        return out, res

    def _report_names(self, res):
        reports = res["params"]["reports"] if isinstance(res, dict) else []
        return [(action["report_name"], action["context"]["active_ids"]) for action in reports]

    def test_dispatch_label_without_meli(self):
        out, _res = self._validate_pick()
        self.assertFalse(out.meli_label_available)
        out.picking_type_id.shipping_label_format = "zpl"
        action = out.action_print_shipping_label()
        self.assertEqual(action["report_name"], "stock_ux.custom_label_transfer_template_view_zpl")

    def test_meli_label_found_from_any_transfer_of_the_sale(self):
        # Odumbo attaches the label to the first transfer of the sale: the delivery finds it through the sale.
        self._attach_meli_labels(self.pick)
        out, _res = self._validate_pick()
        self.assertTrue(out.meli_label_available)
        report = self.env["ir.actions.report"]
        self.assertEqual(report._render_qweb_pdf("stock_ux.action_report_meli_label_pdf", out.ids)[0], PDF_LABEL)
        self.assertEqual(report._render_qweb_text("stock_ux.action_report_meli_label_zpl", out.ids)[0], ZPL_LABEL)
        out.picking_type_id.shipping_label_format = "pdf"
        action = out.action_print_shipping_label()
        self.assertEqual(action["report_name"], "stock_ux.report_meli_label_pdf")

    def test_meli_report_without_label(self):
        with self.assertRaises(UserError):
            self.env["ir.actions.report"]._render_qweb_text("stock_ux.action_report_meli_label_zpl", self.pick.ids)

    def test_meli_report_menu_only_with_label(self):
        reports = self.env.ref("stock_ux.action_report_meli_label_pdf") | self.env.ref(
            "stock_ux.action_report_meli_label_zpl"
        )
        self.assertFalse(reports.get_valid_action_reports("stock.picking", self.pick.ids))
        self._attach_meli_labels(self.pick)
        self.assertEqual(set(reports.get_valid_action_reports("stock.picking", self.pick.ids)), set(reports.ids))

    def test_dispatch_report_menu_only_without_meli_label(self):
        reports = self.env.ref("stock_ux.action_custom_label_transfer_template_zpl") | self.env.ref(
            "stock_ux.action_custom_label_transfer_template_view_pdf"
        )
        self.assertEqual(set(reports.get_valid_action_reports("stock.picking", self.pick.ids)), set(reports.ids))
        self._attach_meli_labels(self.pick)
        self.assertFalse(reports.get_valid_action_reports("stock.picking", self.pick.ids))

    def test_autoprint_on_pick_prints_the_delivery_label(self):
        self._attach_meli_labels(self.pick)
        self.pick.picking_type_id.write({"auto_print_shipping_label": True, "shipping_label_format": "zpl"})
        out, res = self._validate_pick()
        self.assertIn(("stock_ux.report_meli_label_zpl", out.ids), self._report_names(res))

    def test_autoprint_dispatch_label_in_pdf(self):
        self.pick.picking_type_id.write({"auto_print_shipping_label": True, "shipping_label_format": "pdf"})
        out, res = self._validate_pick()
        self.assertIn(("stock_ux.custom_label_transfer_template_view_pdf", out.ids), self._report_names(res))

    def test_no_autoprint_without_the_option(self):
        self._attach_meli_labels(self.pick)
        self.pick.picking_type_id.auto_print_shipping_label = False
        _out, res = self._validate_pick()
        names = [name for name, _ids in self._report_names(res)]
        self.assertNotIn("stock_ux.report_meli_label_zpl", names)
        self.assertNotIn("stock_ux.custom_label_transfer_template_view_zpl", names)
