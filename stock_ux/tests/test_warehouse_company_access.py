##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestWarehouseCompanyAccess(TransactionCase):
    """A warehouse is readable from every company the user has permission on.

    What runs on its own (invoicing from the delivery, eCommerce) ticks no
    company in the selector, so tying the warehouse to the ticked ones leaves
    those flows without a warehouse to work with.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "T83029 selling company"})
        cls.other_company = cls.env["res.company"].create({"name": "T83029 stock owner"})
        cls.other_warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.other_company.id)], limit=1)
        cls.user = cls.env["res.users"].create(
            {
                "name": "T83029 user of both companies",
                "login": "t83029-both",
                "company_id": cls.company.id,
                "company_ids": [Command.set((cls.company | cls.other_company).ids)],
                "group_ids": [Command.link(cls.env.ref("stock.group_stock_manager").id)],
            }
        )

    def _warehouses_of(self, user, active_companies):
        return (
            self.env["stock.warehouse"]
            .with_user(user)
            .with_context(allowed_company_ids=active_companies.ids)
            .search([])
        )

    def test_warehouse_of_a_company_that_is_not_ticked_is_readable(self):
        warehouses = self._warehouses_of(self.user, self.company)

        self.assertIn(self.other_warehouse, warehouses)

    def test_user_without_permission_on_the_company_does_not_see_its_warehouse(self):
        self.user.company_ids = [Command.set(self.company.ids)]

        warehouses = self._warehouses_of(self.user, self.company)

        self.assertNotIn(self.other_warehouse, warehouses)

    def test_writing_still_needs_the_company_ticked(self):
        """Only reading is widened: editing a warehouse keeps asking for its company."""
        warehouse = self.other_warehouse.with_user(self.user).with_context(allowed_company_ids=self.company.ids)

        with self.assertRaises(AccessError):
            warehouse.write({"name": "Renamed from the other company"})
