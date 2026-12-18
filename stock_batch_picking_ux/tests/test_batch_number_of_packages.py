##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBatchNumberOfPackages(TransactionCase):
    """A batch with a partner sets the packages of its pickings, or computes
    them when the operation type does; a batch with several partners leaves
    them to each picking."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner_a = cls.env["res.partner"].create({"name": "Customer A"})
        cls.partner_b = cls.env["res.partner"].create({"name": "Customer B"})
        cls.product = cls.env["product.product"].create({"name": "Packages product", "is_storable": True})
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.picking_type_out = cls.warehouse.out_type_id
        cls.picking_type_out.write({"restrict_number_package": True, "number_of_packages": False})
        cls.stock_loc = cls.picking_type_out.default_location_src_id
        cls.customer_loc = cls.env.ref("stock.stock_location_customers")
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.stock_loc, 100)

    def _new_delivery(self, partner, product=None):
        product = product or self.product
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.picking_type_out.id,
                "partner_id": partner.id,
                "location_id": self.stock_loc.id,
                "location_dest_id": self.customer_loc.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": 1,
                            "location_id": self.stock_loc.id,
                            "location_dest_id": self.customer_loc.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        return picking

    def _new_batch(self, pickings):
        return self.env["stock.picking.batch"].create(
            {"picking_type_id": self.picking_type_out.id, "picking_ids": [(6, 0, pickings.ids)]}
        )

    def test_multi_partner_batch_uses_picking_packages(self):
        picking_a = self._new_delivery(self.partner_a)
        picking_b = self._new_delivery(self.partner_b)
        batch = self._new_batch(picking_a | picking_b)
        self.assertFalse(batch.partner_id)
        picking_a.number_of_packages = 2
        picking_b.number_of_packages = 3

        batch.action_done()

        self.assertEqual(batch.state, "done")
        self.assertEqual(picking_a.number_of_packages, 2)
        self.assertEqual(picking_b.number_of_packages, 3)

    def test_multi_partner_batch_names_pickings_without_packages(self):
        picking_a = self._new_delivery(self.partner_a)
        picking_b = self._new_delivery(self.partner_b)
        batch = self._new_batch(picking_a | picking_b)
        picking_a.number_of_packages = 2

        with self.assertRaises(UserError) as error:
            batch.action_done()

        self.assertIn(picking_b.name, str(error.exception))
        self.assertNotIn(picking_a.name, str(error.exception))

    def test_single_partner_batch_copies_its_packages(self):
        pickings = self._new_delivery(self.partner_a) | self._new_delivery(self.partner_a)
        batch = self._new_batch(pickings)
        self.assertEqual(batch.partner_id, self.partner_a)

        with self.assertRaises(UserError):
            batch.action_done()

        batch.number_of_packages = 4
        batch.action_done()

        self.assertEqual(batch.state, "done")
        self.assertEqual(pickings.mapped("number_of_packages"), [4, 4])

    def test_multi_partner_batch_with_computed_packages(self):
        self.picking_type_out.number_of_packages = True
        picking_a = self._new_delivery(self.partner_a)
        picking_b = self._new_delivery(self.partner_b)
        batch = self._new_batch(picking_a | picking_b)
        picking_a.action_put_in_pack()
        picking_b.action_put_in_pack()

        batch.action_done()

        self.assertEqual(batch.state, "done")
        self.assertEqual(picking_a.number_of_packages, 1)
        self.assertEqual(picking_b.number_of_packages, 1)

    def test_single_partner_batch_with_computed_packages(self):
        self.picking_type_out.number_of_packages = True
        pickings = self._new_delivery(self.partner_a) | self._new_delivery(self.partner_a)
        batch = self._new_batch(pickings)
        for picking in pickings:
            picking.action_put_in_pack()

        self.assertEqual(batch.number_of_packages, 2)
        with Form(batch) as batch_form, self.assertRaises(AssertionError):
            batch_form.number_of_packages = 5

        batch.action_done()

        self.assertEqual(batch.state, "done")
        self.assertEqual(batch.number_of_packages, 2)
        self.assertEqual(pickings.mapped("number_of_packages"), [1, 1])

    def test_single_partner_batch_counts_a_shared_package_once(self):
        self.picking_type_out.number_of_packages = True
        pickings = self._new_delivery(self.partner_a) | self._new_delivery(self.partner_a)
        batch = self._new_batch(pickings)
        batch.action_put_in_pack()

        self.assertEqual(batch.number_of_packages, 1)

        batch.action_done()

        self.assertEqual(batch.number_of_packages, 1)
        # Each picking counts the package it travels in.
        self.assertEqual(pickings.mapped("number_of_packages"), [1, 1])

    def test_computed_packages_skip_a_detached_picking(self):
        self.picking_type_out.number_of_packages = True
        product_without_stock = self.env["product.product"].create({"name": "No stock", "is_storable": True})
        picking = self._new_delivery(self.partner_a)
        waiting_picking = self._new_delivery(self.partner_a, product_without_stock)
        batch = self._new_batch(picking | waiting_picking)
        picking.action_put_in_pack()

        batch.action_done()

        self.assertEqual(picking.number_of_packages, 1)
        self.assertFalse(waiting_picking.batch_id)
        self.assertEqual(waiting_picking.number_of_packages, 0)
