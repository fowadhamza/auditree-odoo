/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/**
 * Tap the options in order: the first one tapped gets 1, the next 2, and so on.
 * Tapping a ranked option takes it out and the ones after it move up.
 */
export class PollBallot extends Component {
    static template = "xn_partner_poll.Ballot";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = useState({ options: [], order: [], saved: false, busy: false });
        onWillStart(() => this.load());
    }

    async load() {
        const options = await this.orm.call("xn.poll", "xn_get_ballot", [[this.props.record.resId]]);
        this.state.options = options;
        this.state.order = options
            .filter((o) => o.rank)
            .sort((a, b) => a.rank - b.rank)
            .map((o) => o.id);
        this.state.saved = this.state.order.length > 0;
    }

    rank(id) {
        return this.state.order.indexOf(id) + 1;
    }

    get next() {
        return this.state.order.length + 1;
    }

    get complete() {
        return this.state.order.length === this.state.options.length;
    }

    toggle(id) {
        const index = this.state.order.indexOf(id);
        if (index >= 0) {
            this.state.order.splice(index, 1);
        } else {
            this.state.order.push(id);
        }
        this.state.saved = false;
    }

    clear() {
        this.state.order = [];
        this.state.saved = false;
    }

    async submit() {
        this.state.busy = true;
        try {
            await this.orm.call("xn.poll", "xn_submit_ballot", [
                [this.props.record.resId],
                [...this.state.order],
            ]);
            this.state.saved = true;
            this.notification.add("Your vote is saved. Other partners cannot see it.", { type: "success" });
            await this.action.doAction({ type: "ir.actions.client", tag: "soft_reload" });
        } finally {
            this.state.busy = false;
        }
    }
}

registry.category("view_widgets").add("xn_poll_ballot", { component: PollBallot });
