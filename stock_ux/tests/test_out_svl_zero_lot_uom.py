from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestOutSvlZeroLotUom(TransactionCase):
    """Salida en gramos de un producto en kg valorizado por lote: un lote que
    redondea a 0 kg no debe romper la validación con `float division by zero`.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref("stock.group_production_lot")
        cls.uom_kg = cls.env.ref("uom.product_uom_kgm")
        cls.uom_g = cls.env.ref("uom.product_uom_gram")
        cls.stock_location = cls.env.ref("stock.stock_location_stock")
        cls.supplier_location = cls.env.ref("stock.stock_location_suppliers")
        cls.customer_location = cls.env.ref("stock.stock_location_customers")
        cls.product = cls.env["product.product"].create(
            {
                "name": "Lot valuated in kg",
                "is_storable": True,
                "tracking": "lot",
                "lot_valuated": True,
                "uom_id": cls.uom_kg.id,
                "uom_po_id": cls.uom_kg.id,
                "standard_price": 10.0,
            }
        )
        cls.lot_a, cls.lot_b = cls.env["stock.lot"].create(
            [{"name": name, "product_id": cls.product.id} for name in ("LOT-A", "LOT-B")]
        )

    def _picking(self, src, dest, lines):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.env.ref("stock.picking_type_in").id
                if src == self.supplier_location
                else self.env.ref("stock.picking_type_out").id,
                "location_id": src.id,
                "location_dest_id": dest.id,
            }
        )
        uom = lines[0][2]
        move = self.env["stock.move"].create(
            {
                "name": self.product.name,
                "product_id": self.product.id,
                "product_uom": uom.id,
                "product_uom_qty": sum(qty for _lot, qty, _uom in lines),
                "picking_id": picking.id,
                "location_id": src.id,
                "location_dest_id": dest.id,
            }
        )
        picking.action_confirm()
        move.move_line_ids.unlink()
        for lot, qty, _uom in lines:
            self.env["stock.move.line"].create(
                {
                    "move_id": move.id,
                    "picking_id": picking.id,
                    "product_id": self.product.id,
                    "product_uom_id": uom.id,
                    "lot_id": lot.id,
                    "quantity": qty,
                    "location_id": src.id,
                    "location_dest_id": dest.id,
                    "picked": True,
                }
            )
        return picking

    def test_out_lot_rounding_to_zero_is_skipped(self):
        self._picking(
            self.supplier_location,
            self.stock_location,
            [(self.lot_a, 10.0, self.uom_kg), (self.lot_b, 10.0, self.uom_kg)],
        ).button_validate()
        delivery = self._picking(
            self.stock_location,
            self.customer_location,
            [(self.lot_a, 10.0, self.uom_g), (self.lot_b, 1.25, self.uom_g)],
        )
        # 10 g is 0.01 kg, 1.25 g rounds to 0.0 kg in the product UoM
        delivery.button_validate()
        self.assertEqual(delivery.state, "done")
        layers = delivery.move_ids.stock_valuation_layer_ids
        self.assertEqual(layers.lot_id, self.lot_a)
        self.assertAlmostEqual(layers.quantity, -0.01)
