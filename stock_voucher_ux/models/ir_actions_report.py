##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import io
import re

from odoo import models, tools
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

        pages_with_products = 0

        for page_num in range(len(pdf_reader.pages)):
            try:
                page = pdf_reader.pages[page_num]
                text = page.extract_text()
                if not text:
                    continue
                text_lower = text.lower()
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

    def _get_deliveryslip_pages(self, report_name, pickings, pdf_content=None):
        """Hojas con productos del remito de cada entrega, sin contar las copias."""
        if not pickings:
            return {}
        if pdf_content is not None:
            streams = {pickings.id: pdf_content}
        elif (tools.config["test_enable"] or tools.config["test_file"]) and not self.env.context.get(
            "force_report_rendering"
        ):
            # Same fallback as _render_qweb_pdf: tests have no worker free for wkhtmltopdf.
            streams = {}
        else:
            # One render, split by transfer when the core can; else each transfer is rendered alone.
            streams = {
                res_id: data["stream"].getvalue()
                for res_id, data in self._render_qweb_pdf_prepare_streams(report_name, {}, pickings.ids).items()
                if res_id and data.get("stream")
            }
            for res_id in set(pickings.ids) - set(streams):
                data = self._render_qweb_pdf_prepare_streams(report_name, {}, [res_id]).get(res_id) or {}
                if data.get("stream"):
                    streams[res_id] = data["stream"].getvalue()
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
