# -*- coding: utf-8 -*-
from odoo import models, fields, _

GROUP_MANAGER = 'xn_subscription.group_xn_subscription_manager'


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    xn_seat_count = fields.Integer(
        string='Licences', compute='_compute_xn_seat_count', groups=GROUP_MANAGER)

    def _compute_xn_seat_count(self):
        data = self.env['xn.subscription.seat']._read_group(
            [('employee_id', 'in', self.ids), ('date_end', '=', False)],
            ['employee_id'], ['__count'])
        counts = {employee.id: count for employee, count in data}
        for employee in self:
            employee.xn_seat_count = counts.get(employee.id, 0)

    def action_xn_view_seats(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'xn_subscription.action_xn_subscription_seat')
        action['domain'] = [('employee_id', '=', self.id)]
        action['context'] = {'default_employee_id': self.id,
                             'search_default_in_use': 1}
        action['display_name'] = _("Licences of %s", self.name)
        return action
