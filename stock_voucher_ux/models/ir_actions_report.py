##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import html
import io
import json
import re

from odoo import _, models
from odoo.exceptions import UserError
from PyPDF2 import PdfFileReader


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _get_voucher_copies_from_url(self, url):
        """Copias (campo aeroo ``copies``) del reporte que se imprime,
        resuelto por su ``report_name`` en la URL."""
        marker = "/report/aeroo/"
        if marker not in url:
            return None
        report_name = url.split(marker)[1].split("?")[0].split("/")[0]
        report = self.search([("report_name", "=", report_name)], limit=1)
        return report.copies if report else None

    def _count_pages_with_products(self, pdf_reader, picking):
        """
        Cuenta las páginas que realmente contienen productos
        analizando el contenido de texto de cada página.
        Usa identificadores de producto (código interno, código de barras)
        para la detección, de forma independiente del idioma.
        """
        move_lines = picking.move_line_ids

        # Si no hay move_lines, usar move_ids como fallback
        if not move_lines:
            move_lines = picking.move_ids

        # Recopilar identificadores de producto
        product_identifiers = set()
        for line in move_lines:
            product = getattr(line, "product_id", None)
            if product:
                if product.default_code:
                    product_identifiers.add(product.default_code.lower().strip())
                if product.barcode:
                    product_identifiers.add(product.barcode.lower().strip())

        # The numbers printed on the sheet must not be taken for a quantity or a product code.
        # Without prefix, only the zero-padded ones: another one could be a real quantity.
        numbers = [
            re.compile(r"(?<!\d)%s(?!\d)" % r"\s*".join(map(re.escape, name.lower())))
            for name in picking.voucher_ids.mapped("name")
            if name and (not name.isdigit() or name.startswith("0"))
        ]

        pages_with_products = 0

        for page_num in range(len(pdf_reader.pages)):
            try:
                page = pdf_reader.pages[page_num]
                text = page.extract_text()
                if not text:
                    continue
                text_lower = text.lower()
                for number in numbers:
                    text_lower = number.sub(" ", text_lower)
                if product_identifiers and any(pid in text_lower for pid in product_identifiers):
                    has_products = True
                else:
                    # Fallback: patrón numérico genérico (independiente del idioma)
                    has_products = bool(re.search(r"\b\d+[.,]\d+\b", text_lower))

                if has_products:
                    pages_with_products += 1

            except Exception:
                # Si hay error extrayendo texto, asumimos que tiene productos
                pages_with_products += 1

        # Asegurar que al menos hay 1 página con productos
        return max(1, pages_with_products)

    def _count_voucher_sheets(self, content, picking, copies):
        """Sheets of one copy of the PDF: the ones with products, and all of them."""
        reader = PdfFileReader(io.BytesIO(content))
        total = max(1, len(reader.pages) // (copies or 1))
        return min(self._count_pages_with_products(reader, picking), total), total

    def _get_voucher_sheets(self, picking, content, copies, render):
        """Numbers a pre-printed aeroo voucher needs, whatever the way it is printed.

        :param content: the report without numbers
        :param render: renders the report again and returns its content
        """
        try:
            sheets, total = self._count_voucher_sheets(content, picking, copies)
        except Exception:
            # Not a PDF (like .doc): assign only 1 voucher
            return 1
        if not picking._can_assign_numbers():
            return sheets
        # Sheets that were already empty without numbers do not take one.
        empty_sheets = total - sheets

        def count_sheets():
            numbered = render()
            try:
                with_products, numbered_total = self._count_voucher_sheets(numbered, picking, copies)
            except Exception as error:
                raise UserError(
                    _(
                        "The delivery slip could not be generated with its numbers, so no number was assigned.\n%s",
                        self._get_report_error(numbered) or _("The report is not a PDF. Please print it again."),
                    )
                ) from error
            return max(with_products, numbered_total - empty_sheets)

        return picking._get_numbered_sheets(sheets, count_sheets)

    def _get_report_error(self, content):
        """Aeroo answers its errors as a document instead of raising them: get the message."""
        try:
            return json.loads(html.unescape(content.decode()))["data"]["message"]
        except Exception:
            return False

    def _get_deliveryslip_pages(self, report_name, pickings, pdf_content=None):
        """Hojas con productos del remito de cada entrega, sin contar las copias."""
        if not pickings:
            return {}
        if pdf_content is not None:
            streams = {pickings.id: pdf_content}
        else:
            # One render, split by transfer when the core can; else each transfer is rendered alone.
            streams = self._get_pdf_streams(report_name, pickings.ids)
            for res_id in set(pickings.ids) - set(streams):
                streams.update(self._get_pdf_streams(report_name, [res_id]))
        report = self.search([("report_name", "=", report_name)], limit=1)
        # l10n_ar_copies comes from l10n_ar_ux, which this module does not depend on.
        copies = report.l10n_ar_copies if report and "l10n_ar_copies" in report._fields else None
        divisor = {"triplicado": 3, "duplicado": 2}.get(copies, 1)
        pages = {}
        for picking in pickings:
            try:
                reader = PdfFileReader(io.BytesIO(streams[picking.id]))
                pages[picking.id] = min(
                    self._count_pages_with_products(reader, picking), int(len(reader.pages) / divisor)
                )
            except Exception:
                pages[picking.id] = 1
        return pages

    def _get_pdf_streams(self, report_name, res_ids):
        """PDF bytes per record, through the same path as _render_qweb_pdf (report_type, tests)."""
        collected_streams, report_type = self._pre_render_qweb_pdf(report_name, res_ids=res_ids)
        if report_type != "pdf":
            return {}
        return {
            res_id: data["stream"].getvalue()
            for res_id, data in collected_streams.items()
            if res_id and data.get("stream")
        }
