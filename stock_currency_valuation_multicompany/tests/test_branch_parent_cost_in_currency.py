from odoo.addons.stock_account_multicompany_ux.tests.test_branch_parent_cost import TestBranchParentCostCommon
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestBranchParentCostCurrency(TestBranchParentCostCommon):
    """'Parent's cost, stock on the branches' with a secondary valuation currency
    (stock_currency_valuation): the average in that currency also counts the branches' units."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.secondary_currency = cls.env["res.currency"].create(
            {"name": "SCB", "symbol": "$", "rounding": 0.01, "active": True}
        )
        cls.categ.with_company(cls.parent).valuation_currency_id = cls.secondary_currency

    def _receive_in_currency(self, company, warehouse, quantity, unit_cost, unit_cost_in_currency):
        """Receive with a manual value in both currencies, as "Adjust Valuation" sets it."""
        move = (
            self.env["stock.move"]
            .with_company(company)
            .create(
                {
                    "product_id": self.product.id,
                    "location_id": self.supplier_location.id,
                    "location_dest_id": warehouse.lot_stock_id.id,
                    "product_uom": self.product.uom_id.id,
                    "product_uom_qty": quantity,
                    "picking_type_id": warehouse.in_type_id.id,
                    "price_unit": unit_cost,
                    "value_manual": unit_cost * quantity,
                }
            )
        )
        self.env["product.value"].search([("move_id", "=", move.id)]).value_in_currency = (
            unit_cost_in_currency * quantity
        )
        move._action_confirm()
        move._action_assign()
        move.picked = True
        move._action_done()
        return move

    def _deliver(self, company, warehouse, quantity):
        move = (
            self.env["stock.move"]
            .with_company(company)
            .create(
                {
                    "product_id": self.product.id,
                    "location_id": warehouse.lot_stock_id.id,
                    "location_dest_id": self.env.ref("stock.stock_location_customers").id,
                    "product_uom": self.product.uom_id.id,
                    "product_uom_qty": quantity,
                    "picking_type_id": warehouse.out_type_id.id,
                }
            )
        )
        move._action_confirm()
        move._action_assign()
        move.picked = True
        move._action_done()
        return move

    def _costs_in_currency(self):
        return (
            round(self.product.with_company(self.parent).standard_price_in_currency, 2),
            round(self.product.with_company(self.branch).standard_price_in_currency, 2),
        )

    def test_branches_take_the_currency(self):
        self.assertEqual(self.categ.with_company(self.branch).valuation_currency_id, self.secondary_currency)

    def test_average_in_currency_counts_branch_quantities(self):
        """The parent receives 10 units at USD 1, the branch holds 10 and the parent
        receives 10 at USD 2: (20 at 1 + 10 at 2) / 30, not (10 at 1 + 10 at 2) / 20."""
        self._receive_in_currency(self.parent, self.parent_warehouse, 10, 1000.0, 1.0)
        self.assertEqual(self._costs_in_currency(), (1.0, 1.0))

        self._receive(self.branch, self.branch_warehouse, 10, 1000.0)

        self._receive_in_currency(self.parent, self.parent_warehouse, 10, 2000.0, 2.0)
        self.assertAlmostEqual(self.product.with_company(self.parent).standard_price, 1333.33, places=2)
        self.assertEqual(self._costs_in_currency(), (1.33, 1.33))

    def test_fifo_branches_copy_the_layers_cost(self):
        """With FIFO on the parent the branches copy its cost in currency, which comes from
        the layers at their own value in currency, not from today's rate."""
        self.categ.with_company(self.parent).property_cost_method = "fifo"
        self._receive_in_currency(self.parent, self.parent_warehouse, 10, 1000.0, 1.0)
        self.assertEqual(self._costs_in_currency(), (1.0, 1.0))

        # The branch holds 10 more units: the cost is still the parent's layers, 30 / 20 units,
        # not the layers plus the branch's units priced at the last one
        self._receive(self.branch, self.branch_warehouse, 10, 1000.0)
        self._receive_in_currency(self.parent, self.parent_warehouse, 10, 2000.0, 2.0)
        self.assertEqual(self._costs_in_currency(), (1.5, 1.5))

        delivery = self._deliver(self.branch, self.branch_warehouse, 4)
        self.assertAlmostEqual(delivery.value, 6000.0, places=2)
        self.assertAlmostEqual(delivery.value_in_currency, 6.0, places=2)
