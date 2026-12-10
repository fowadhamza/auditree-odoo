# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class XnSubscriptionSeat(models.Model):
    _name = 'xn.subscription.seat'
    _description = 'Subscription Seat'
    _rec_name = 'account'
    _order = 'subscription_id, date_end desc, account'

    subscription_id = fields.Many2one(
        'xn.subscription', required=True, index=True, ondelete='cascade')
    account = fields.Char(
        string='Account or Device', required=True,
        help="The email address or device name the licence is assigned to.")
    employee_id = fields.Many2one(
        'hr.employee', string='Employee', index=True, ondelete='set null',
        help="Filled automatically when the account is an employee's work email. "
             "Empty for shared mailboxes.")
    employee_left = fields.Boolean(
        string='Has Left', compute='_compute_employee_left',
        help="The employee is archived in Odoo but still holds this seat.")
    date_start = fields.Date(string='Assigned On', default=fields.Date.context_today)
    date_end = fields.Date(string='Freed On')
    note = fields.Char(string='Notes')

    @api.depends('employee_id', 'employee_id.active')
    def _compute_employee_left(self):
        for seat in self:
            employee = seat.sudo().employee_id
            seat.employee_left = bool(employee) and not employee.active

    @api.constrains('subscription_id', 'account', 'date_end')
    def _check_account_once(self):
        for seat in self.filtered(lambda s: not s.date_end):
            same = seat.subscription_id.seat_ids.filtered(
                lambda s: not s.date_end
                and s.account.strip().lower() == seat.account.strip().lower())
            if len(same) > 1:
                raise ValidationError(_(
                    "%(account)s already has a seat on %(subscription)s.",
                    account=seat.account, subscription=seat.subscription_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        new_list = []
        for vals in vals_list:
            vals = dict(vals, account=(vals.get('account') or '').strip())
            if not vals.get('employee_id') and '@' in vals['account']:
                vals['employee_id'] = self._xn_find_employee(vals['account']).id
            new_list.append(vals)
        return super().create(new_list)

    @api.model
    def _xn_find_employee(self, email):
        # '=ilike' treats "_" as any character, hence the exact check.
        employees = self.env['hr.employee'].sudo().with_context(
            active_test=False).search([('work_email', '=ilike', email)])
        employees = employees.filtered(
            lambda e: e.work_email.lower() == email.lower())
        return employees.sorted('active', reverse=True)[:1]

    def action_free(self):
        self.filtered(lambda s: not s.date_end).write(
            {'date_end': fields.Date.context_today(self)})
