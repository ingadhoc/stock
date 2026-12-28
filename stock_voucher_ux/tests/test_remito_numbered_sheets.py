##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import io
import json
import urllib.parse
from unittest.mock import patch

from odoo import http
from odoo.tests import HttpCase, tagged
from PyPDF2 import PdfFileReader
from reportlab.pdfgen.canvas import Canvas


@tagged("post_install", "-at_install")
class TestRemitoNumberedSheets(HttpCase):
    """The numbers printed on a pre-printed voucher can add sheets: each one needs its number."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sequence = cls.env["ir.sequence"].create(
            {
                "name": "Test numbered sheets",
                "code": "stock.voucher",
                "prefix": "0017-",
                "padding": 8,
                "implementation": "no_gap",
                "number_next": 3253,
            }
        )
        cls.book = cls.env["stock.book"].create(
            {
                "name": "Preimpreso numbered sheets",
                "sequence_id": cls.sequence.id,
                "lines_per_voucher": 9,
                "autoprinted": False,
            }
        )
        picking_type = cls.env.ref("stock.picking_type_out")
        picking_type.write({"book_required": True, "book_id": cls.book.id, "auto_print_delivery_slip": False})
        product = cls.env["product.product"].create(
            {"name": "Producto numbered sheets", "type": "consu", "default_code": "NUMSHEET"}
        )
        src = cls.env.ref("stock.stock_location_stock")
        dest = cls.env.ref("stock.stock_location_customers")
        cls.picking = cls.env["stock.picking"].create(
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
        )
        cls.picking.action_confirm()
        cls.picking.move_ids.quantity = 1.0
        cls.picking.with_context(skip_sms=True).button_validate()
        cls.report = cls.env["ir.actions.report"].create(
            {
                "name": "Remito numbered sheets",
                "model": "stock.picking",
                "report_type": "aeroo",
                "report_name": "test_numbered_sheets_remito",
                "copies": 1,
            }
        )

    def _download(self, layout):
        """``layout``: quantity of numbers -> sheets, or None if it is not a PDF. It can also raise,
        as a template does. The last sheet has no products."""

        def _render_aeroo(report, report_ref, docids, data=None):
            picking = report.env["stock.picking"].browse(docids)
            sheets = layout(len(picking.voucher_ids))
            if not sheets:
                return b"<p>Odoo Server Error</p>", "html", "error"
            stream = io.BytesIO()
            canvas = Canvas(stream)
            for sheet in range(sheets):
                canvas.drawString(20, 800, "Remitos: " + ",".join(picking.voucher_ids.mapped("name")))
                # No product code, and the quantity next to the brand: nothing tells it is a product.
                canvas.drawString(20, 700, "Marca: ACME1,00" if sheet < sheets - 1 else "Entregar de 8 a 17")
                canvas.showPage()
            canvas.save()
            return stream.getvalue(), "pdf", "remito.pdf"

        self.authenticate("admin", "admin")
        context = urllib.parse.quote(json.dumps({"active_ids": self.picking.ids, "assign": True}))
        url = f"/report/aeroo/{self.report.report_name}/{self.picking.id}?context={context}"
        Report = self.registry["ir.actions.report"]
        with patch.object(Report, "_render_aeroo", _render_aeroo):
            response = self.url_open(
                "/report/download",
                data={
                    "data": json.dumps([url, "aeroo"]),
                    "context": json.dumps({}),
                    "token": "dummy",
                    "csrf_token": http.Request.csrf_token(self),
                },
            )
        self.env.invalidate_all()
        return response

    def _print_and_assign(self, layout):
        response = self._download(layout)
        self.assertEqual(response.status_code, 200)
        return len(PdfFileReader(io.BytesIO(response.content)).pages)

    def _assert_nothing_numbered(self, response, message):
        self.assertIn("Odoo Server Error", response.text)
        self.assertIn(message, response.text)
        self.assertFalse(self.picking.voucher_ids)
        self.assertEqual(self.sequence.number_next_actual, 3253)

    def _assert_numbers(self, quantity):
        self.assertEqual(
            sorted(self.picking.voucher_ids.mapped("name")),
            ["0017-%08d" % number for number in range(3253, 3253 + quantity)],
        )
        self.assertEqual(self.picking.voucher_ids.book_id, self.book)
        self.assertEqual(self.sequence.number_next_actual, 3253 + quantity, "Counting must not consume numbers.")

    def test_every_sheet_takes_a_number(self):
        """Each printed sheet uses the pre-printed book, with products recognized on it or not."""
        self.assertEqual(self._print_and_assign(lambda numbers: 3), 3)
        self._assert_numbers(3)

    def test_copies_share_the_numbers(self):
        self.report.copies = 2
        self.assertEqual(self._print_and_assign(lambda numbers: 6), 6)
        self._assert_numbers(3)

    def test_numbers_that_add_sheets(self):
        """10 sheets without numbers; 10 numbers make 13, and 13 numbers fit in 13."""
        self.assertEqual(self._print_and_assign(lambda numbers: 13 if numbers else 10), 13)
        self._assert_numbers(13)

    def test_numbers_that_settle_slowly(self):
        """A long voucher needs several rounds, each one adding fewer sheets."""
        needed = {0: 37, 37: 50, 50: 55, 55: 58, 58: 62, 62: 65, 65: 65}
        self._print_and_assign(lambda numbers: needed[numbers])
        self._assert_numbers(65)

    def test_failed_count_assigns_nothing(self):
        """The voucher is printed without numbers, but fails with them."""
        response = self._download(lambda numbers: None if numbers else 2)
        self._assert_nothing_numbered(response, "The report is not a PDF")

    def test_template_error_is_shown(self):
        """A template that only stands one number: the user has to see what fails in it."""

        def layout(numbers):
            if numbers > 1:
                raise ValueError("Expected singleton: stock.picking.voucher")
            return 2

        response = self._download(layout)
        self._assert_nothing_numbered(response, "could not be generated with its numbers")
        self.assertIn("Expected singleton: stock.picking.voucher", response.text)

    def test_count_while_someone_else_takes_the_same_numbers(self):
        """Counting must not collide with a print of the same book that already took those numbers."""
        other = self.env["stock.picking"].create(
            {
                "picking_type_id": self.picking.picking_type_id.id,
                "location_id": self.picking.location_id.id,
                "location_dest_id": self.picking.location_dest_id.id,
                "book_id": self.book.id,
            }
        )
        self.env["stock.picking.voucher"].create(
            {"name": "0017-00003253", "book_id": self.book.id, "picking_id": other.id}
        )
        seen = []

        def count_sheets():
            seen.append(self.picking.voucher_ids.mapped("name"))
            self.assertEqual(self.picking.voucher_ids.book_id, self.book, "A template can read the book.")
            return 2

        self.assertEqual(self.picking._get_numbered_sheets(2, count_sheets), 2)
        self.assertEqual(seen, [["0017-00003253", "0017-00003254"]])
        self.assertFalse(self.picking.voucher_ids)

    def test_sheets_that_never_settle_assign_nothing(self):
        """Each number adds one more sheet: no quantity is enough."""
        response = self._download(lambda numbers: numbers + 1)
        self._assert_nothing_numbered(response, "needs more sheets each time")
