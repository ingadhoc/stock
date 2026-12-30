from freezegun import freeze_time
from odoo import Command

from .common import TestStockCurrencyValuationCommon


class TestDeliveryAndReturn(TestStockCurrencyValuationCommon):
    """Tests de Op 4 (entrega) y Op 5 (devolución) — TESTING.md."""

    def _transfer(self, source, destination, qty, date_str):
        with freeze_time(date_str):
            picking = self.env["stock.picking"].create(
                {
                    "picking_type_id": self.warehouse.int_type_id.id,
                    "location_id": source.id,
                    "location_dest_id": destination.id,
                    "move_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "product_uom_qty": qty,
                                "uom_id": self.uom_unit.id,
                                "location_id": source.id,
                                "location_dest_id": destination.id,
                            }
                        )
                    ],
                }
            )
            picking.action_confirm()
            move = picking.move_ids
            move.quantity = qty
            move.picked = True
            picking.button_validate()
            self.assertEqual(picking.state, "done")
        return picking, move

    def test_back_from_a_consumption_location(self):
        """What comes back from a consumption location comes in at cost in both
        currencies, with a return or with a transfer of its own, not at today's rate."""
        location = self.env["stock.location"].create(
            {"name": "SCV Consumption", "usage": "inventory", "company_id": self.company.id}
        )
        self._purchase_receipt(10, 1000, self.INVERSE_D1, self.DAY_1)
        picking, out_move = self._transfer(self.stock_location, location, 4, self.DAY_2)
        self._assert_almost(out_move.value_in_currency, -4.0)

        _picking, back_move = self._transfer(location, self.stock_location, 2, self.DAY_3)
        self._assert_almost(back_move.value, 2000)
        self._assert_almost(back_move.value_in_currency, 2.0)

        _picking, return_move = self._return(picking, 2, self.DAY_3)
        self._assert_almost(return_move.value, 2000)
        self._assert_almost(return_move.value_in_currency, 2.0)

    def _seed_two_receipts(self):
        """Estado base para Op 4/5: 20 unid, total_value_in_currency = 30.17, avg ≈ 1.51."""
        self._purchase_receipt(qty=10, price_unit=1000, inverse_rate=self.INVERSE_D1, date_str=self.DAY_1)
        # LC sobre la primera recepción (Op 2 con rate Día 2)
        self._landed_cost(
            picking=self.env["stock.picking"].search([("partner_id", "=", self.vendor.id)], order="id desc", limit=1),
            amount=200,
            inverse_rate=self.INVERSE_D2,
            date_str=self.DAY_2,
        )
        self._purchase_receipt(qty=10, price_unit=2400, inverse_rate=self.INVERSE_D2, date_str=self.DAY_2)
        product = self._product()
        self.assertEqual(product.qty_available, 20)
        self.assertAlmostEqual(product.total_value_in_currency, 30.17, places=2)
        self.assertAlmostEqual(product.standard_price_in_currency, 1.51, places=2)

    def test_delivery_does_not_change_std_price_in_currency(self):
        """Op 4: OUT con picking no-purchase. `_set_value` valúa al AVCO vigente
        (standard_price_in_currency previo al move). El AVCO en USD NO se recompute en OUTs.
        """
        self._seed_two_receipts()
        picking, move = self._delivery(qty=5, date_str=self.DAY_2)

        # Odoo 20: el valor de una salida es negativo, en las dos monedas.
        self.assertAlmostEqual(move.value, -8550, places=2)
        # AVCO vigente: 5 × 1.508335 ≈ 7.54
        self.assertAlmostEqual(move.value_in_currency, -7.54, places=2)

        product = self._product()
        self.assertEqual(product.qty_available, 15)
        # OUT no dispara recompute de standard_price_in_currency
        self.assertAlmostEqual(product.standard_price_in_currency, 1.51, places=2)
        self.assertAlmostEqual(product.total_value_in_currency, 22.63, places=2)

    def test_delivery_value_matches_avco_replay(self):
        """`move.value_in_currency` del OUT y el `out_value` que usa internamente el
        replay del AVCO (`out_value = qty × AVCO vigente`) son ahora el mismo cálculo,
        así que coinciden por construcción.
        """
        self._seed_two_receipts()
        product = self._product()
        avg_before = product.standard_price_in_currency

        _picking, move = self._delivery(qty=5, date_str=self.DAY_2)
        product = self._product()

        self.assertAlmostEqual(move.value_in_currency, -5 * avg_before, places=2)
        # OUT vía AVCO: total = 30.17 - 5 × avg_before ≈ 30.17 - 5 × 1.5085 ≈ 22.6275
        expected_total = 30.17 - 5 * avg_before
        self.assertAlmostEqual(product.total_value_in_currency, expected_total, places=2)

    def test_return_comes_back_at_the_value_it_went_out_with(self):
        """Op 5: devolución del cliente — vuelve al valor en moneda con que salió (como el
        core en moneda de compañía), no a los pesos convertidos a la cotización del día.
        El AVCO en USD no cambia.
        """
        self._seed_two_receipts()
        delivery, delivery_move = self._delivery(qty=5, date_str=self.DAY_2)

        return_pick, return_move = self._return(delivery, qty=2, date_str=self.DAY_3)

        self.assertAlmostEqual(return_move.value, 3420, places=2)
        # 2/5 of what went out (5 × 1.508335), not 3420 ARS at the Day 3 rate (2.28)
        self.assertAlmostEqual(return_move.value_in_currency, -delivery_move.value_in_currency * 2 / 5, places=2)
        self.assertAlmostEqual(return_move.value_in_currency, 3.02, places=2)

        product = self._product()
        self.assertEqual(product.qty_available, 17)
        self.assertAlmostEqual(product.total_value_in_currency, 25.65, places=2)
        self.assertAlmostEqual(product.standard_price_in_currency, 1.51, places=2)

    def test_goods_received_again_after_a_vendor_return(self):
        """Received, sent back to the vendor and received again: valued as the purchase
        (USD 30), like the core, not at the average they went out with (USD 20)."""
        self._purchase_receipt(qty=10, price_unit=1000, inverse_rate=self.INVERSE_D1, date_str=self.DAY_1)
        receipt, _move = self._purchase_receipt(
            qty=10, price_unit=3000, inverse_rate=self.INVERSE_D1, date_str=self.DAY_1
        )
        vendor_return, out_move = self._return(receipt, qty=10, date_str=self.DAY_1)
        self.assertAlmostEqual(out_move.value_in_currency, -20, places=2)

        _picking, move = self._return(vendor_return, qty=10, date_str=self.DAY_1)

        self.assertAlmostEqual(move.value, 30000, places=2)
        self.assertAlmostEqual(move.value_in_currency, 30, places=2)

    def test_goods_received_again_take_the_rate_of_the_original_receipt(self):
        """The rate of the day changed since: the goods come back at the one they came in
        with, as the company value is still the purchase's."""
        receipt, _move = self._purchase_receipt(
            qty=10, price_unit=1000, inverse_rate=self.INVERSE_D1, date_str=self.DAY_1
        )
        vendor_return, _out_move = self._return(receipt, qty=4, date_str=self.DAY_2)

        _picking, move = self._return(vendor_return, qty=4, date_str=self.DAY_3)

        self.assertAlmostEqual(move.value, 4000, places=2)
        self.assertAlmostEqual(move.value_in_currency, 4, places=2)

    def test_goods_received_again_after_the_bill(self):
        """With no manual rate the original receipt is valued at the rate of its bill."""
        receipt, original_move = self._purchase_receipt(qty=10, price_unit=1000, inverse_rate=0, date_str=self.DAY_1)
        with freeze_time(self.DAY_2):
            order = original_move.purchase_line_id.order_id
            bill = self.env["account.move"].browse(order.action_create_invoice()["res_id"])
            bill.invoice_date = self.DAY_2
            bill.action_post()
        self.assertAlmostEqual(original_move.value_in_currency, 8.33, places=2)
        vendor_return, _out_move = self._return(receipt, qty=4, date_str=self.DAY_2)

        _picking, move = self._return(vendor_return, qty=4, date_str=self.DAY_3)

        self.assertAlmostEqual(move.value, 4000, places=2)
        self.assertAlmostEqual(move.value_in_currency, 3.33, places=2)

    def test_goods_received_again_with_a_manual_rate(self):
        receipt, _move = self._purchase_receipt(
            qty=10, price_unit=1000, inverse_rate=self.INVERSE_D1, date_str=self.DAY_1
        )
        vendor_return, _out_move = self._return(receipt, qty=4, date_str=self.DAY_2)
        with freeze_time(self.DAY_3):
            picking = vendor_return._create_return()
            picking.inverse_currency_rate = 2000.0
            picking.move_ids.write({"product_uom_qty": 4, "quantity": 4, "picked": True})
            picking.button_validate()

        self.assertAlmostEqual(picking.move_ids.value_in_currency, 2, places=2)
