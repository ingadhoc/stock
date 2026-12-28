/** @odoo-module **/
import { ForecastedButtons } from "@stock/stock_forecasted/forecasted_buttons";
import { patch } from '@web/core/utils/patch';
import { markup } from "@odoo/owl";


patch(ForecastedButtons.prototype, {
    async _onClickTrace(){
        // productId is a template or a variant id depending on resModel
        const action = await this.orm.call(this.resModel, "action_view_stock_move", [[this.productId]]);
        if (action.help) {
            action.help = markup(action.help);
        }
        return this.actionService.doAction(action, {
            additionalContext: {
                search_default_done: 1,
                search_default_future: 1,
                search_default_picking_type: 1,
                pivot_measures: ["quantity", "__count__"],
            },
        });
    }
});
