# -*- coding: utf-8 -*-
from odoo import models, fields, api


class XnSubscriptionPayment(models.Model):
    _name = 'xn.subscription.payment'
    _description = 'Subscription Payment'
    _order = 'date desc, id desc'
    _rec_name = 'subscription_id'

    subscription_id = fields.Many2one(
        'xn.subscription', required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one(related='subscription_id.company_id', store=True)
    company_currency_id = fields.Many2one(
        related='company_id.currency_id', string='Company Currency')
    # Copied, not related: the history stays with the department that paid.
    department_id = fields.Many2one('hr.department', string='Department')
    date = fields.Date(string='Payment Date', required=True,
                       default=fields.Date.context_today)
    is_renewal = fields.Boolean(
        string='Renewal', default=True,
        help="Off for an extra charge in between, such as a seat added part way "
             "through the month.")
    renewal_date = fields.Date(
        string='Renewal Covered', help="The renewal date this payment was for.")
    seats = fields.Integer()
    currency_id = fields.Many2one('res.currency', required=True)
    amount = fields.Monetary(string='Invoice Amount', required=True)
    amount_company = fields.Monetary(
        string='Amount Paid', required=True, currency_field='company_currency_id',
        help="The amount that left the account, in the company currency.")
    invoice_number = fields.Char()
    invoice_file = fields.Binary(string='Invoice', attachment=True)
    invoice_filename = fields.Char()
    note = fields.Char(string='Notes')

    @api.model_create_multi
    def create(self, vals_list):
        new_list = []
        for vals in vals_list:
            sub = self.env['xn.subscription'].browse(vals.get('subscription_id'))
            new_list.append(dict({'department_id': sub.department_id.id,
                                  'currency_id': sub.currency_id.id}, **vals))
        return super().create(new_list)
