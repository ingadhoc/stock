##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import io
import json

from odoo import http
from odoo.tests import HttpCase, tagged
from reportlab.pdfgen.canvas import Canvas


@tagged("post_install", "-at_install")
class TestRemitoBatchPrint(HttpCase):
    """Un remito preimpreso con varias entregas numera cada una, no sólo la última."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sequence = cls.env["ir.sequence"].create(
            {
                "name": "Test stock voucher batch",
                "code": "stock.voucher",
                "prefix": "0001-",
                "padding": 8,
                "implementation": "no_gap",
            }
        )
        cls.book = cls.env["stock.book"].create(
            {
                "name": "Preimpreso batch test",
                "sequence_id": sequence.id,
                "lines_per_voucher": 25,
                "autoprinted": False,
            }
        )
        picking_type = cls.env.ref("stock.picking_type_out")
        picking_type.write(
            {
                "book_required": True,
                "book_id": cls.book.id,
                "voucher_required": False,
                "allow_voucher_before_validation": False,
                "auto_print_delivery_slip": False,
            }
        )
        products = cls.env["product.product"].create(
            [
                {"name": "Producto remito batch %s" % i, "default_code": "RBT%03d" % i, "type": "consu"}
                for i in range(120)
            ]
        )
        src = cls.env.ref("stock.stock_location_stock")
        dest = cls.env.ref("stock.stock_location_customers")

        def picking_vals(lines):
            return {
                "picking_type_id": picking_type.id,
                "location_id": src.id,
                "location_dest_id": dest.id,
                "book_id": cls.book.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "name": product.name,
                            "product_id": product.id,
                            "product_uom_qty": 1.0,
                            "product_uom": product.uom_id.id,
                            "location_id": src.id,
                            "location_dest_id": dest.id,
                        },
                    )
                    for product in products[:lines]
                ],
            }

        # La segunda ocupa más de una hoja: es la que cuenta el render por entrega.
        cls.pickings = cls.env["stock.picking"].create([picking_vals(n) for n in (1, 120, 1, 1)])
        cls.pickings.action_confirm()
        cls.pickings.move_ids.quantity = 1.0
        # La última queda sin validar: imprimirla es vista previa y no numera.
        cls.pending = cls.pickings[-1]
        cls.pickings -= cls.pending
        cls.pickings.with_context(skip_sms=True).button_validate()
        cls.long_picking = cls.pickings[1]

    def _download(self, pickings):
        self.authenticate("admin", "admin")
        url = "/report/pdf/stock.report_deliveryslip/%s" % ",".join(map(str, pickings.ids))
        return self.url_open(
            "/report/download",
            data={
                "data": json.dumps([url, "qweb-pdf"]),
                "context": json.dumps({}),
                "token": "dummy",
                "csrf_token": http.Request.csrf_token(self),
            },
        )

    def test_one_report_numbers_every_picking(self):
        self.assertTrue(all(p.state == "done" for p in self.pickings))
        self.assertFalse(self.pickings.voucher_ids)
        # Orden distinto al de creación: los números siguen el orden del PDF.
        ordered = self.pickings[::-1]
        response = self._download(ordered)
        self.assertEqual(response.status_code, 200)
        ordered.invalidate_recordset(["voucher_ids"])
        for picking in self.pickings:
            self.assertTrue(picking.voucher_ids, "%s quedó sin número de remito" % picking.name)
        numbers = [p.voucher_ids.sorted("name")[:1].name for p in ordered]
        self.assertEqual(len(set(ordered.voucher_ids.mapped("name"))), len(ordered.voucher_ids))
        self.assertEqual(numbers, sorted(numbers), "Los números siguen el orden de las hojas del PDF.")

    def test_mixed_report_numbers_nothing(self):
        """Una entrega que no se numera en el medio del PDF correría los números del talonario."""
        response = self._download(self.pickings[:1] | self.pending | self.pickings[1:])
        # Como el core, el error vuelve en el cuerpo para que el cliente lo muestre.
        self.assertIn("Odoo Server Error", response.text)
        self.assertIn(self.pending.name, response.text)
        self.pickings.invalidate_recordset(["voucher_ids"])
        self.assertFalse(self.pickings.voucher_ids | self.pending.voucher_ids)

    def test_count_pages_of_each_picking(self):
        """Un remito de varias hojas consume un número por hoja; el conteo necesita el PDF real."""
        Report = self.env["ir.actions.report"].with_context(force_report_rendering=True)
        pages = Report._get_deliveryslip_pages("stock.report_deliveryslip", self.pickings)
        self.assertEqual(pages[self.pickings[0].id], 1)
        self.assertGreater(pages[self.long_picking.id], 1)

    def test_sheet_without_products_takes_a_number(self):
        """A last sheet with only the terms and conditions uses the pre-printed book too."""
        stream = io.BytesIO()
        canvas = Canvas(stream)
        for text in ("[RBT000] 1,00", "Terminos y condiciones"):
            canvas.drawString(20, 700, text)
            canvas.showPage()
        canvas.save()
        picking = self.pickings[0]
        pages = self.env["ir.actions.report"]._get_deliveryslip_pages(
            "stock.report_deliveryslip", picking, stream.getvalue()
        )
        # l10n_ar_ux can print the copies in the same PDF.
        report = self.env["ir.actions.report"]._get_report_from_name("stock.report_deliveryslip")
        copies = report.l10n_ar_copies if "l10n_ar_copies" in report._fields else False
        self.assertEqual(pages[picking.id], 1 if copies in ("duplicado", "triplicado") else 2)
