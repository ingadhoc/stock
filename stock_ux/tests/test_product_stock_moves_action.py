from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestProductStockMovesAction(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.single = cls.env["product.template"].create({"name": "Single variant", "type": "consu"})
        attribute = cls.env["product.attribute"].create(
            {"name": "Size", "value_ids": [Command.create({"name": "S"}), Command.create({"name": "M"})]}
        )
        cls.multi = cls.env["product.template"].create(
            {
                "name": "Two variants",
                "type": "consu",
                "attribute_line_ids": [
                    Command.create({"attribute_id": attribute.id, "value_ids": [Command.set(attribute.value_ids.ids)]})
                ],
            }
        )

    def test_template_with_one_variant_filters_by_the_variant(self):
        action = self.single.action_view_stock_move()
        self.assertEqual(action["domain"], [("product_id.product_tmpl_id", "in", self.single.ids)])
        self.assertEqual(action["context"]["search_default_product_id"], self.single.product_variant_id.id)

    def test_template_with_several_variants_shows_them_all(self):
        self.assertEqual(self.multi.product_variant_count, 2)
        action = self.multi.action_view_stock_move()
        self.assertEqual(action["domain"], [("product_id.product_tmpl_id", "in", self.multi.ids)])
        self.assertNotIn("search_default_product_id", action["context"])

    def test_variant_filters_by_itself(self):
        variant = self.multi.product_variant_ids[1]
        action = variant.action_view_stock_move()
        self.assertEqual(action["domain"], [("product_id", "=", variant.id)])
        self.assertEqual(action["context"]["search_default_product_id"], variant.id)
