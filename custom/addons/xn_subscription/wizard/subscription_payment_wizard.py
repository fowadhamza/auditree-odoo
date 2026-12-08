# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import format_date


class XnSubscriptionPaymentWizard(models.TransientModel):
    _name = 'xn.subscription.payment.wizard'
    _description = 'Record Subscription Payment'

    subscription_id = fields.Many2one('xn.subscription', required=True, readonly=True)
    pricing = fields.Selection(related='subscription_id.pricing')
    current_renewal_date = fields.Date(
        related='subscription_id.next_renewal_date', string='Renewal Covered')
    company_currency_id = fields.Many2one(
        related='subscription_id.company_id.currency_id', string='Company Currency')
    currency_id = fields.Many2one(related='subscription_id.currency_id')
    foreign_currency = fields.Boolean(compute='_compute_foreign_currency')

    is_renewal = fields.Boolean(
        string='This Is the Renewal', default=True,
        help="Turn off for an extra charge in between, such as a seat added part "
             "way through the month. The renewal date then stays as it is.")
    date = fields.Date(string='Payment Date', required=True,
                       default=fields.Date.context_today)
    seats = fields.Integer(
        string='Seats Billed', compute='_compute_seats', store=True, readonly=False)
    amount = fields.Monetary(
        string='Invoice Amount', compute='_compute_amount', store=True, readonly=False)
    amount_company = fields.Monetary(
        string='Amount Paid', currency_field='company_currency_id',
        help="The amount that left the account, from the bank or card statement.")
    next_renewal_date = fields.Date(
        compute='_compute_next_renewal_date', store=True, readonly=False)
    invoice_number = fields.Char()
    invoice_file = fields.Binary(string='Invoice')
    invoice_filename = fields.Char()
    note = fields.Char(string='Notes')

    @api.depends('subscription_id')
    def _compute_foreign_currency(self):
        for wizard in self:
            wizard.foreign_currency = (
                wizard.currency_id != wizard.company_currency_id)

    # One method per field: a value given for one field of a shared compute
    # would leave the others empty.
    @api.depends('subscription_id', 'is_renewal')
    def _compute_seats(self):
        for wizard in self:
            wizard.seats = (
                wizard.subscription_id.seats_purchased if wizard.is_renewal else 0)

    @api.depends('subscription_id', 'is_renewal')
    def _compute_amount(self):
        for wizard in self:
            sub = wizard.subscription_id
            # A usage-based bill is entered from the invoice every time.
            wizard.amount = (
                sub.cycle_amount if wizard.is_renewal and sub.pricing != 'usage'
                else 0.0)

    @api.depends('subscription_id', 'is_renewal')
    def _compute_next_renewal_date(self):
        for wizard in self:
            wizard.next_renewal_date = (
                wizard.subscription_id._xn_following_renewal()
                if wizard.is_renewal and wizard.subscription_id else False)

    @api.onchange('seats')
    def _onchange_seats(self):
        if self.is_renewal and self.pricing == 'seat':
            self.amount = self.seats * self.subscription_id.price

    def action_confirm(self):
        self.ensure_one()
        sub = self.subscription_id
        paid = self.amount_company if self.foreign_currency else self.amount
        if self.amount <= 0 or paid <= 0:
            raise UserError(_("Enter the amount on the invoice and the amount paid."))
        if self.is_renewal:
            if not self.next_renewal_date:
                raise UserError(_("Enter the next renewal date."))
            if sub.next_renewal_date and self.next_renewal_date <= sub.next_renewal_date:
                raise UserError(_(
                    "The next renewal date must be after the current one (%s).",
                    format_date(self.env, sub.next_renewal_date)))
            if sub.pricing == 'seat' and self.seats <= 0:
                raise UserError(_("Enter the number of seats billed."))
        self.env['xn.subscription.payment'].create({
            'subscription_id': sub.id,
            'date': self.date,
            'is_renewal': self.is_renewal,
            'renewal_date': sub.next_renewal_date if self.is_renewal else False,
            'seats': self.seats,
            'amount': self.amount,
            'amount_company': paid,
            'invoice_number': self.invoice_number,
            'invoice_file': self.invoice_file,
            'invoice_filename': self.invoice_filename,
            'note': self.note,
        })
        if not self.is_renewal:
            return
        sub._xn_todos('renewal').with_user(self.env.user).action_feedback(
            feedback=_("Payment recorded"))
        vals = {'next_renewal_date': self.next_renewal_date}
        if self.next_renewal_date == sub._xn_following_renewal() and sub.renewal_day:
            # Keep the 31st as the renewal day after a 30-day month.
            vals['renewal_day'] = sub.renewal_day
        if sub.pricing == 'seat':
            vals.update(seats_purchased=self.seats, price=self.amount / self.seats)
        elif sub.pricing == 'fixed':
            vals['price'] = self.amount
        sub.write(vals)
