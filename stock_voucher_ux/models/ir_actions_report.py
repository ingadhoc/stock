##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
import html
import io
import json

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

    def _count_voucher_sheets(self, content, copies=1):
        """Sheets of one copy of the PDF. All of them: each one uses a sheet of the pre-printed book."""
        return max(1, len(PdfFileReader(io.BytesIO(content)).pages) // (copies or 1))

    def _get_voucher_sheets(self, picking, content, copies, render):
        """Numbers a pre-printed aeroo voucher needs, whatever the way it is printed.

        :param content: the report without numbers
        :param render: renders the report again and returns its content
        """
        try:
            sheets = self._count_voucher_sheets(content, copies)
        except Exception:
            # Not a PDF (like .doc): assign only 1 voucher
            return 1
        if not picking._can_assign_numbers():
            return sheets

        def count_sheets():
            numbered = render()
            try:
                return self._count_voucher_sheets(numbered, copies)
            except Exception as error:
                raise UserError(
                    _(
                        "The delivery slip could not be generated with its numbers, so no number was assigned.\n%s",
                        self._get_report_error(numbered) or _("The report is not a PDF. Please print it again."),
                    )
                ) from error

        return picking._get_numbered_sheets(sheets, count_sheets)

    def _get_report_error(self, content):
        """Aeroo answers its errors as a document instead of raising them: get the message."""
        try:
            return json.loads(html.unescape(content.decode()))["data"]["message"]
        except Exception:
            return False

    def _get_deliveryslip_pages(self, report_name, pickings, pdf_content=None):
        """Hojas del remito de cada entrega, sin contar las copias."""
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
                pages[picking.id] = self._count_voucher_sheets(streams[picking.id], divisor)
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
