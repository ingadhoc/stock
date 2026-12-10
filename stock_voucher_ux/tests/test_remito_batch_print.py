##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import json

from odoo import http
from odoo.tests import HttpCase, tagged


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
        product = cls.env["product.product"].create({"name": "Producto remito batch", "type": "consu"})
        src = cls.env.ref("stock.stock_location_stock")
        dest = cls.env.ref("stock.stock_location_customers")
        cls.pickings = cls.env["stock.picking"].create(
            [
                {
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
                    ],
                }
                for _index in range(4)
            ]
        )
        cls.pickings.action_confirm()
        cls.pickings.move_ids.quantity = 1.0
        # La última queda sin validar: imprimirla es vista previa y no numera.
        cls.pending = cls.pickings[-1]
        cls.pickings -= cls.pending
        cls.pickings.with_context(skip_sms=True).button_validate()

    def test_one_report_numbers_every_picking(self):
        self.assertTrue(all(p.state == "done" for p in self.pickings))
        self.assertFalse(self.pickings.voucher_ids)
        self.authenticate("admin", "admin")
        # Orden distinto al de creación: los números siguen el orden del PDF.
        ordered = self.pickings[::-1] | self.pending
        url = "/report/pdf/stock.report_deliveryslip/%s" % ",".join(map(str, ordered.ids))
        response = self.url_open(
            "/report/download",
            data={
                "data": json.dumps([url, "qweb-pdf"]),
                "context": json.dumps({}),
                "token": "dummy",
                "csrf_token": http.Request.csrf_token(self),
            },
        )
        self.assertEqual(response.status_code, 200)
        ordered.invalidate_recordset(["voucher_ids"])
        for picking in self.pickings:
            self.assertTrue(picking.voucher_ids, "%s quedó sin número de remito" % picking.name)
        self.assertFalse(self.pending.voucher_ids, "Una entrega sin validar no consume número.")
        numbers = [p.voucher_ids[:1].name for p in self.pickings[::-1]]
        self.assertEqual(len(set(numbers)), len(numbers), "Dos entregas no pueden compartir un número.")
        self.assertEqual(numbers, sorted(numbers), "Los números siguen el orden de las hojas del PDF.")
