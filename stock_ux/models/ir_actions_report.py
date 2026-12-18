##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools.pdf import merge_pdf

MELI_LABEL_REPORTS = {
    "stock_ux.report_meli_label_pdf": "pdf",
    "stock_ux.report_meli_label_zpl": "zpl",
}


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _get_meli_labels(self, report, res_ids):
        labels = (
            self.env["stock.picking"]
            .browse(res_ids)
            ._get_meli_label_attachments(MELI_LABEL_REPORTS[report.report_name])
        )
        if not labels:
            raise UserError(_("The selected transfers do not have the Mercado Libre label attached yet."))
        return labels

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        # The Mercado Libre label is not rendered: it is the attachment Odumbo leaves on the transfer.
        report = self._get_report(report_ref)
        if report.report_name in MELI_LABEL_REPORTS:
            labels = self._get_meli_labels(report, res_ids)
            if len(labels) == 1:
                return bytes(labels.raw), "pdf"
            return merge_pdf([bytes(label.raw) for label in labels]), "pdf"
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    @api.model
    def _render_qweb_text(self, report_ref, docids, data=None):
        report = self._get_report(report_ref)
        if report.report_name in MELI_LABEL_REPORTS:
            labels = self._get_meli_labels(report, docids)
            return b"\n".join(bytes(label.raw) for label in labels), "text"
        return super()._render_qweb_text(report_ref, docids, data=data)
