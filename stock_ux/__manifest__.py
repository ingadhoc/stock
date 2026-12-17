##############################################################################
#
#    Copyright (C) 2015  ADHOC SA  (http://www.adhoc.com.ar)
#    All Rights Reserved.
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
{
    "name": "Stock UX",
<<<<<<< 5cd27f4e804110ee0f3f0cd51604c3a31a3205ef
    "version": "20.0.1.2.0",
||||||| c1d748c623f4fd889ef4525a5bff5970d9124c56
    "version": "19.0.1.26.0",
=======
    "version": "19.0.1.27.0",
>>>>>>> c3efb85741adcc35da2de2636bf1da180abf2c2b
    "category": "Warehouse Management",
    "sequence": 14,
    "summary": "",
    "author": "ADHOC SA",
    "website": "www.adhoc.com.ar",
    "images": [],
    "depends": [
        "mail",
        "sale_stock",
    ],
    "data": [
        "security/stock_ux_security.xml",
        "views/product_template_views.xml",
        "views/product_product_views.xml",
        "views/stock_picking_views.xml",
        "views/stock_move_views.xml",
        "views/stock_move_line_views.xml",
        "views/stock_warehouse_orderpoint_views.xml",
        "views/stock_route_views.xml",
        "views/stock_backorder_confirmation_views.xml",
        "views/stock_picking_type_views.xml",
        "views/stock_lot_views.xml",
        "views/report_deliveryslip.xml",
        "views/res_config_settings_views.xml",
        "wizards/stock_operation_wizard_views.xml",
        "wizards/stock_product_zpl_views.xml",
        "report/ir.action.reports.xml",
        "report/picking_templates.xml",
        "views/res_company_views.xml",
        "views/stock_quant_views.xml",
        "report/stock_picking_operations.xml",
        "data/ir_cron.xml",
        "security/ir.access.csv",
    ],
    "installable": True,
    "auto_install": False,
    "application": False,
    "license": "AGPL-3",
}
