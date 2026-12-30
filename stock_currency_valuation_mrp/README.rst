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

Lo fabricado entra, en la moneda secundaria, al valor en esa moneda de lo que consumió, como el estándar lo valúa en la moneda de la compañía. Los componentes cuentan a su propio valor en moneda, así el terminado conserva la cotización a la que entraron. El costo de los centros de trabajo y el costo extra se convierten a la cotización de la fecha de producción. El total se reparte entre el terminado y los subproductos en la misma proporción que en la moneda de la compañía. Aplica a productos con costo FIFO o promedio.

En una subcontratación el costo extra es el servicio del subcontratista y se valúa como cualquier compra: a la cotización de su recepción o, si la compra está en la moneda secundaria, a su propio importe. Si después se factura a otro precio, el valor en moneda del terminado se actualiza.

Si el valor en moneda de un componente cambia después de producir (una factura, un costo en destino o un ajuste manual solo en la moneda), el cambio llega a lo que se fabricó con él y a sus entregas. Si cambia el método de costo de su categoría, lo ya fabricado queda como está, igual que en la moneda de la compañía.

Al desarmar una fabricación, los componentes vuelven al valor en moneda con que salieron.

El costo de venta de un kit lleva en la moneda secundaria la suma de sus componentes, como en la moneda de la compañía. Lo define la categoría del kit: si no tiene moneda de valuación, el costo de venta queda solo en la moneda de la compañía. Un componente sin moneda, o con otra, se convierte a la cotización de la fecha de su entrega.

Limitación: un componente valuado por lote o número de serie sale en 0 en la moneda secundaria, así que el terminado entra sin ese valor.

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
