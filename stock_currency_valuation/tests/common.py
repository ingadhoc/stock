from odoo import fields


def set_on_hand(env, product, quantity):
    warehouse = env["stock.warehouse"].search([("company_id", "=", env.company.id)], limit=1)
    env["stock.quant"].with_context(inventory_mode=True).create(
        {"product_id": product.id, "location_id": warehouse.lot_stock_id.id, "inventory_quantity": quantity}
    ).action_apply_inventory()


def receive_purchase(env, product, quantity, price_unit, currency, currency_rate=0.0, discount=0.0):
    """Compra sin impuestos y su recepcion, opcionalmente con cotizacion manual en el picking."""
    order = env["purchase.order"].create(
        {
            "partner_id": env["res.partner"].create({"name": "Proveedor"}).id,
            "currency_id": currency.id,
            "order_line": [
                (
                    0,
                    0,
                    {
                        "product_id": product.id,
                        "product_qty": quantity,
                        "price_unit": price_unit,
                        "discount": discount,
                        "taxes_id": [(5,)],
                    },
                )
            ],
        }
    )
    order.button_confirm()
    order.picking_ids.currency_rate = currency_rate
    order.picking_ids.button_validate()
    return order


def return_picking(env, picking, quantity, currency_rate=0.0):
    """Devuelve `quantity` de un picking hecho y valida la devolucion, opcionalmente con cotizacion manual."""
    wizard = env["stock.return.picking"].with_context(active_id=picking.id, active_model="stock.picking").create({})
    wizard.product_return_moves.quantity = quantity
    returned = wizard._create_return()
    returned.currency_rate = currency_rate
    returned.move_ids.quantity = quantity
    returned.move_ids.picked = True
    returned.button_validate()
    return returned


def bill_with_price_difference(env, product):
    """OC en USD sin IVA 10 x 52,02, salen 4, factura 10 x 46 con IVA 21%."""
    tax = env["account.tax"].create(
        {"name": "IVA 21% compras", "amount": 21.0, "type_tax_use": "purchase", "company_id": env.company.id}
    )
    order = receive_purchase(env, product, 10.0, 52.02, env.ref("base.USD"))
    set_on_hand(env, product, 6.0)
    order.action_create_invoice()
    bill = order.invoice_ids
    bill.invoice_date = fields.Date.today()
    bill.invoice_line_ids.write({"price_unit": 46.0, "tax_ids": [(6, 0, tax.ids)]})
    bill.action_post()
    return bill


def bill_receipt(env, order, price_unit, currency_rate):
    """Factura de lo recibido a otro precio y con su propia cotizacion (moneda de la compañia por unidad)."""
    order.action_create_invoice()
    bill = order.invoice_ids
    bill.invoice_date = fields.Date.today()
    bill.invoice_line_ids.write({"price_unit": price_unit, "tax_ids": [(5,)]})
    bill.invoice_currency_rate = 1.0 / currency_rate
    bill.action_post()
    return bill


def has_purchase_journal(env):
    return bool(env["account.journal"].search([("type", "=", "purchase"), ("company_id", "=", env.company.id)]))
