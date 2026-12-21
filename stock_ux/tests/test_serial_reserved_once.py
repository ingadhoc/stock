from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSerialReservedOnce(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        warehouse = cls.env.ref("stock.warehouse0")
        cls.picking_type = warehouse.out_type_id
        cls.picking_type.block_manual_lines = True
        cls.stock = warehouse.lot_stock_id
        cls.customers = cls.env.ref("stock.stock_location_customers")
        cls.product = cls.env["product.product"].create(
            {"name": "Serial", "type": "consu", "is_storable": True, "tracking": "serial"}
        )
        cls.lots = cls.env["stock.lot"].create([{"name": f"SN{i}", "product_id": cls.product.id} for i in range(1, 4)])
        for lot in cls.lots[:2]:
            cls.env["stock.quant"]._update_available_quantity(cls.product, cls.stock, 1, lot_id=lot)

    def _picking(self):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.picking_type.id,
                "location_id": self.stock.id,
                "location_dest_id": self.customers.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Serial",
                            "product_id": self.product.id,
                            "product_uom_qty": 1,
                            "location_id": self.stock.id,
                            "location_dest_id": self.customers.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        return picking

    def test_second_line_on_reserved_serial_is_blocked(self):
        first, second = self._picking(), self._picking()
        reserved = first.move_line_ids.lot_id
        self.assertEqual(len(reserved), 1)
        with self.assertRaises(ValidationError):
            self.env["stock.move.line"].create(
                {
                    "move_id": second.move_ids.id,
                    "picking_id": second.id,
                    "product_id": self.product.id,
                    "lot_id": reserved.id,
                    "location_id": self.stock.id,
                    "location_dest_id": self.customers.id,
                    "quantity": 1,
                }
            )

    def test_changing_lot_to_a_reserved_serial_is_blocked(self):
        first, second = self._picking(), self._picking()
        line = second.move_line_ids
        self.assertNotEqual(line.lot_id, first.move_line_ids.lot_id)
        with self.assertRaises(ValidationError):
            line.lot_id = first.move_line_ids.lot_id

    def test_changing_lot_to_a_free_serial_is_allowed(self):
        picking = self._picking()
        free = self.lots - picking.move_line_ids.lot_id
        self.env["stock.quant"]._update_available_quantity(self.product, self.stock, 1, lot_id=self.lots[2])
        picking.move_line_ids.lot_id = free[-1]
        self.assertEqual(picking.move_line_ids.lot_id, free[-1])

    def test_not_blocked_when_picking_type_allows_manual_lines(self):
        self.picking_type.block_manual_lines = False
        first, second = self._picking(), self._picking()
        second.move_line_ids.lot_id = first.move_line_ids.lot_id
        self.assertEqual(second.move_line_ids.lot_id, first.move_line_ids.lot_id)
