.. |company| replace:: ADHOC SA

.. |company_logo| image:: https://raw.githubusercontent.com/ingadhoc/maintainer-tools/master/resources/adhoc-logo.png
   :alt: ADHOC SA
   :target: https://www.adhoc.com.ar

.. |icon| image:: https://raw.githubusercontent.com/ingadhoc/maintainer-tools/master/resources/adhoc-icon.png

.. image:: https://img.shields.io/badge/license-AGPL--3-blue.png
   :target: https://www.gnu.org/licenses/agpl
   :alt: License: AGPL-3

========================================
Stock currency valuation - Manufacturing
========================================

Puente entre ``stock_currency_valuation`` y ``mrp_account``.

Lo fabricado entra, en la moneda secundaria, al valor en esa moneda de lo que consumió, como el estándar lo valúa en la moneda de la compañía. Los componentes cuentan a su propio valor en moneda, así el terminado conserva la cotización a la que entraron. El costo de los centros de trabajo y el costo extra se convierten a la cotización del día, salvo en una subcontratación: ahí el costo extra es el servicio del subcontratista y se valúa como su recepción, como cualquier compra. El total se reparte entre el terminado y los subproductos en la misma proporción que en la moneda de la compañía. Aplica a productos con costo FIFO o promedio. El asiento de la mano de obra de los centros de trabajo se registra solo en la moneda de la compañía, así que con órdenes de trabajo la cuenta de productos en proceso conserva, en moneda, el costo de esa mano de obra.

Installation
============

Se instala solo cuando están ``stock_currency_valuation`` y ``mrp_account``.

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
