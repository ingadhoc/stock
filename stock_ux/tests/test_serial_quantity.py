##############################################################################
# For copyright and license notices, see __manifest__.py file in module root
# directory
##############################################################################
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSerialQuantity(TransactionCase):
    """Our constraint on the move quantity used to be named ``_check_quantity``, which is
    core's own method: core calls it to guard that a serial number holds a single unit, and
    the override swallowed it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref("stock.group_stock_manager")
        cls.location = cls.env.ref("stock.stock_location_stock")
        cls.customers = cls.env.ref("stock.stock_location_customers")
        cls.serial_product = cls.env["product.product"].create(
            {
                "name": "Serial Product",
                "is_storable": True,
                "tracking": "serial",
            }
        )
        cls.lot = cls.env["stock.lot"].create({"name": "SN-1", "product_id": cls.serial_product.id})
        # The rule of the module has nothing to do with tracking: a plain product keeps
        # that scenario down to one mechanism.
        cls.plain_product = cls.env["product.product"].create(
            {
                "name": "Plain Product",
                "is_storable": True,
            }
        )

    def test_an_inventory_count_cannot_put_two_units_on_a_serial(self):
        quant = (
            self.env["stock.quant"]
            .with_context(inventory_mode=True)
            .create(
                {
                    "product_id": self.serial_product.id,
                    "location_id": self.location.id,
                    "lot_id": self.lot.id,
                    "inventory_quantity": 5,
                }
            )
        )

        with self.assertRaises(ValidationError) as error:
            quant.action_apply_inventory()
        # Naming the serial is what tells core's guard from the rule of the module, which
        # must not refuse an adjustment: it has no operation type.
        self.assertIn(self.lot.name, str(error.exception))

    def _create_blocked_transfer(self):
        picking_type = self.env.ref("stock.picking_type_out")
        picking_type.block_additional_quantity = True
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": self.location.id,
                "location_dest_id": self.customers.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.plain_product.id,
                            "product_uom_qty": 1,
                            "location_id": self.location.id,
                            "location_dest_id": self.customers.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        return picking

    def test_a_transfer_still_cannot_exceed_the_initial_demand(self):
        """The excess is refused when validating, not while the quantity is edited."""
        picking = self._create_blocked_transfer()
        picking.move_ids.quantity = 2

        with self.assertRaises(UserError) as error:
            picking.button_validate()
        self.assertIn("initial demand", str(error.exception))

    def test_a_small_excess_follows_the_product_unit_digits(self):
        """An excess below 0.005 is refused when Product Unit has 3 digits."""
        self.env.ref("uom.decimal_product_uom").digits = 3
        picking = self._create_blocked_transfer()
        picking.move_ids.quantity = 1.004

        with self.assertRaises(UserError) as error:
            picking.button_validate()
        self.assertIn("initial demand", str(error.exception))

    def test_the_number_of_packages_is_still_required(self):
        """Both checks of button_validate apply, not only the one on the demand."""
        picking = self._create_blocked_transfer()
        picking.picking_type_id.restrict_number_package = True
        picking.picking_type_id.number_of_packages = False
        picking.move_ids.quantity = 1

        with self.assertRaises(UserError) as error:
            picking.button_validate()
        self.assertIn("number of packages", str(error.exception))

    def test_a_partial_receipt_can_be_split_and_merged(self):
        """Leaving the Barcode app splits a partially received move and merges it back: the
        lines join the move before its demand is restored, which is not an excess."""
        picking_type = self.env.ref("stock.picking_type_in")
        picking_type.block_additional_quantity = True
        suppliers = self.env.ref("stock.stock_location_suppliers")
        lot_product = self.env["product.product"].create(
            {"name": "Lot Product", "is_storable": True, "tracking": "lot"}
        )
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": suppliers.id,
                "location_dest_id": self.location.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": lot_product.id,
                            "product_uom_qty": 30,
                            "location_id": suppliers.id,
                            "location_dest_id": self.location.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        move = picking.move_ids
        move.move_line_ids.write({"lot_name": "LOT-1", "quantity": 25, "picked": True})
        self.env.flush_all()

        pending = move._create_backorder()
        pending._merge_moves(merge_into=move)

        self.assertEqual(picking.move_ids, move)
        self.assertEqual(move.product_uom_qty, 30)
        self.assertEqual(move.move_line_ids.filtered("lot_name").quantity, 25)
