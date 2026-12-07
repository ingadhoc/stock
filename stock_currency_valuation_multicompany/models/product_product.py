from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _run_average_batch_in_currency(self, at_date=None, lot=None, force_recompute=False):
        """Twin of stock_account_multicompany_ux's ``_run_average_batch`` in the secondary
        currency: with the parent's cost and stock on the branches, the parent's average in
        currency also counts the units of its branches, as it does in company currency."""
        group_products = self._get_group_average_products().filtered("valuation_currency_id")
        if lot or not group_products or (not at_date and not force_recompute):
            return super()._run_average_batch_in_currency(at_date=at_date, lot=lot, force_recompute=force_recompute)
        prices, values = super(ProductProduct, self - group_products)._run_average_batch_in_currency(
            at_date=at_date, lot=lot, force_recompute=force_recompute
        )
        group_prices, group_values = group_products._run_group_average_batch(at_date=at_date, in_currency=True)
        return {**prices, **group_prices}, {**values, **group_values}
