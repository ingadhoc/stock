.. |company| replace:: ADHOC SA

.. |company_logo| image:: https://raw.githubusercontent.com/ingadhoc/maintainer-tools/master/resources/adhoc-logo.png
   :alt: ADHOC SA
   :target: https://www.adhoc.com.ar

.. |icon| image:: https://raw.githubusercontent.com/ingadhoc/maintainer-tools/master/resources/adhoc-icon.png

.. image:: https://img.shields.io/badge/license-AGPL--3-blue.png
   :target: https://www.gnu.org/licenses/agpl
   :alt: License: AGPL-3

========================
Stock Currency Valuation
========================

Values the inventory in a second currency, set per product category, alongside the company currency, and books that amount on the stock valuation entries.

#. **Valuation currency per category.** Every product of the category also computes its cost and inventory value in that currency, with standard, average or FIFO cost.
#. **Value in currency** on stock moves, quants, value adjustments, the average cost report and the landed costs (original, additional and final cost).
#. **Purchases.** A receipt from a purchase in the valuation currency takes the purchase amount, from the bill or, while not billed, from the order. The rate of the receipt can be typed by hand: it sets the company amount while the receipt is not billed; once billed, the bill rules. A purchase in another currency is converted with the rate of the receipt or, without it, at the bill date (the receipt date while not billed).
#. **Outgoing moves** are valued at the cost in currency (standard and average) or at the layers they consume (FIFO), with a negative value as in company currency. A customer return, or a component of an unbuild order, comes back at the value it went out with. Products valued by lot or serial number are not valued in currency when they go out.
#. **Journal entries with amount in currency** on the stock valuation line of: moves to or from a location with its own valuation account, landed costs, the cost of goods sold of the customer invoice (the expense line stays in company currency), the price difference of a standard cost product billed in the valuation currency, the inventory closing (one line per product) with its accruals, and the valuation wizard.
#. **Replenishment:** adds the "Average Cost in Currency" replenishment base cost.

Installation
============

To install this module, you need to:

#. Only need to install the module

Configuration
=============

To configure this module, you need to:

#. Go to Inventory > Configuration > Product Categories and set the Valuation Currency of the category.
#. Give the category its own stock valuation account, used only by products valued in that currency, so the balance in currency of the account matches the inventory in currency. An account shared with products valued in no currency works too: on the closing, each product valued in the currency books its own amount.

Usage
=====

To use this module, you need to:

#. Receive a purchase of a product of the category. On the receipt, type the rate if needed, next to the valuation currency.
#. Check the value in currency on the stock moves, the quants, the product cost and the average cost report.
#. Close the inventory valuation: the closing and its accruals carry the amount in currency on the stock valuation lines.

Keep in mind:

#. The inventory valuation report shows the company currency only.
#. A stock valuation account shared by products valued in different currencies cannot state them all: its closing stays in company currency.
#. Entries booked before installing the module carry no amount in currency. The first full closing books what is missing, with no company amount.
#. Changing the valuation currency of a category that already has stock is not supported.

.. image:: https://odoo-community.org/website/image/ir.attachment/5784_f2813bd/datas
   :alt: Try me on Runbot
   :target: http://runbot.adhoc.com.ar/

Bug Tracker
===========

Bugs are tracked on `GitHub Issues
<https://github.com/ingadhoc/stock/issues>`_. In case of trouble, please
check there if your issue has already been reported. If you spotted it first,
help us smashing it by providing a detailed and welcomed feedback.

Credits
=======

Images
------

* |company| |icon|

Contributors
------------

Maintainer
----------

|company_logo|

This module is maintained by the |company|.

To contribute to this module, please visit https://www.adhoc.com.ar.
