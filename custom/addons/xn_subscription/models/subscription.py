# -*- coding: utf-8 -*-
import logging
from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import models, fields, api, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import format_date, formataddr

_logger = logging.getLogger(__name__)

DEFAULT_FROM = 'hr@auditree.com'
# Reminder days when the record does not set its own. Items billed every month
# or two would otherwise be under reminder all the time.
SHORT_CYCLE_DAYS = '7'
LONG_CYCLE_DAYS = '30, 15, 7'
TERM_DAYS = {30, 15, 7}
# A paused item reminds before it is due to resume.
RESUME_DAYS = {7}
# The Operations Manager is included from this many days before the date.
OPS_DAYS = 7
# "No reminder sent yet": higher than any reminder day.
NOT_REMINDED = 9999

GROUP_USER = 'xn_subscription.group_xn_subscription_user'
GROUP_MANAGER = 'xn_subscription.group_xn_subscription_manager'

# Set by managers only: a responsible person may update their own
# subscription but not hand it over or move its cost to another department.
MANAGER_FIELDS = {'responsible_id', 'department_id', 'kind', 'company_id', 'active'}


class XnSubscription(models.Model):
    _name = 'xn.subscription'
    _description = 'Subscription'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'next_renewal_date, name'

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    kind = fields.Selection([
        ('subscription', 'Subscription or Licence'),
        ('bill', 'Recurring Bill'),
    ], string='Type', default='subscription', required=True, tracking=True,
        help="Recurring bills are costs such as rent, electricity and internet.")
    state = fields.Selection([
        ('active', 'Active'),
        ('paused', 'Paused'),
        ('inactive', 'Not Active'),
    ], string='Status', default='active', required=True, tracking=True,
        help="Paused stops renewal reminders until Resume On, which gets its own "
             "reminder. Not Active keeps the record for future use and stops "
             "all reminders.")
    resume_date = fields.Date(
        string='Resume On', tracking=True,
        help="When a paused item is due to restart. The responsible person is "
             "reminded 7 days before and asked to resume it or set it to Not "
             "Active. Leave empty if there is no date.")
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company)
    company_currency_id = fields.Many2one(
        related='company_id.currency_id', string='Company Currency')

    vendor_name = fields.Char(
        string='Vendor Name', tracking=True, index=True,
        help="The name everyone knows, e.g. Microsoft, Canva, Anthropic.")
    # Companies only: every employee and user also has a contact, and they
    # filled this list.
    vendor_id = fields.Many2one(
        'res.partner', string='Billing Company', tracking=True,
        domain=[('is_company', '=', True)],
        help="The company named on the invoice, if it differs from the vendor.")
    department_id = fields.Many2one(
        'hr.department', string='Department', tracking=True,
        help="The one department this cost belongs to.")
    responsible_id = fields.Many2one(
        'res.users', string='Responsible', tracking=True,
        domain=[('share', '=', False)],
        help="Gets the reminders and records each renewal. They are given "
             "access to the Subscriptions app automatically.")
    login_url = fields.Char(string='Login Page')
    account_email = fields.Char(
        string='Registered Email',
        help="The account the subscription is under. Do not store passwords here.")
    note = fields.Html(
        string='Notes', help="Do not store passwords, card or bank details here.")

    cycle = fields.Selection([
        ('1', 'Monthly'),
        ('2', 'Every 2 Months'),
        ('3', 'Quarterly'),
        ('6', 'Half-Yearly'),
        ('12', 'Yearly'),
        ('24', 'Every 2 Years'),
        ('36', 'Every 3 Years'),
    ], string='Billing Cycle', default='1', required=True, tracking=True)
    auto_renew = fields.Boolean(
        string='Renews Automatically', tracking=True,
        help="The vendor charges it without anyone paying an invoice.")
    start_date = fields.Date()
    next_renewal_date = fields.Date(string='Next Renewal', index=True, tracking=True)
    renewal_day = fields.Integer(
        help="Day of the month it renews on, so that a renewal on the 30th or "
             "31st returns to that day after a shorter month.")
    term_end_date = fields.Date(
        string='Commitment Ends', tracking=True,
        help="For a longer commitment that is billed in parts, such as a yearly "
             "Microsoft 365 agreement billed monthly.")

    pricing = fields.Selection([
        ('fixed', 'Fixed Amount'),
        ('seat', 'Per Seat'),
        ('usage', 'Based on Usage'),
    ], default='fixed', required=True, tracking=True)
    currency_id = fields.Many2one(
        'res.currency', required=True, tracking=True,
        default=lambda self: self.env.company.currency_id)
    price = fields.Monetary(
        string='Amount', tracking=True,
        help="Per billing cycle, including tax. For Per Seat, the amount of one seat.")
    cycle_amount = fields.Monetary(
        string='Amount per Cycle', compute='_compute_costs', store=True)
    monthly_cost = fields.Monetary(
        string='Monthly Cost', compute='_compute_costs', store=True,
        currency_field='company_currency_id',
        help="In the company currency. Based on the last recorded payment for "
             "usage-based and foreign currency items.")

    seat_ids = fields.One2many('xn.subscription.seat', 'subscription_id', string='Seats')
    seats_purchased = fields.Integer(
        string='Seats Purchased', tracking=True,
        help="Licences bought, or the limit of a free plan.")
    seats_used = fields.Integer(
        string='Assigned', compute='_compute_seats', store=True)
    seats_available = fields.Integer(
        string='Available', compute='_compute_seats', store=True)

    payment_ids = fields.One2many(
        'xn.subscription.payment', 'subscription_id', string='Payments')

    reminder_days = fields.Char(
        compute='_compute_reminder_days', store=True, readonly=False, tracking=True,
        help="Days before the renewal date, separated by commas.")
    days_left = fields.Integer(compute='_compute_days_left')
    can_manage = fields.Boolean(compute='_compute_can_manage')
    renewal_reminded = fields.Integer(default=NOT_REMINDED, copy=False)
    term_reminded = fields.Integer(default=NOT_REMINDED, copy=False)
    resume_reminded = fields.Integer(default=NOT_REMINDED, copy=False)

    _sql_constraints = [
        ('price_positive', 'CHECK(price >= 0)', 'The amount cannot be negative.'),
        ('seats_positive', 'CHECK(seats_purchased >= 0)',
         'The number of seats cannot be negative.'),
    ]

    # -- Computes -----------------------------------------------------------

    @api.depends('seat_ids.date_end', 'seats_purchased')
    def _compute_seats(self):
        for sub in self:
            sub.seats_used = len(sub.seat_ids.filtered(lambda s: not s.date_end))
            # Nothing entered as purchased means unknown, not a shortage.
            sub.seats_available = (
                sub.seats_purchased - sub.seats_used if sub.seats_purchased else 0)

    @api.depends('pricing', 'price', 'seats_purchased', 'cycle', 'currency_id',
                 'company_id.currency_id', 'payment_ids.amount',
                 'payment_ids.amount_company', 'payment_ids.date',
                 'payment_ids.is_renewal')
    def _compute_costs(self):
        for sub in self:
            company_currency = sub.company_id.currency_id
            last = sub.payment_ids.filtered(lambda p: p.is_renewal and p.date).sorted(
                lambda p: (p.date, p._origin.id or 0))[-1:]
            if sub.pricing == 'usage':
                amount = last.amount
            elif sub.pricing == 'seat':
                amount = sub.price * sub.seats_purchased
            else:
                amount = sub.price
            sub.cycle_amount = amount
            if sub.currency_id == company_currency:
                cost = amount
            elif last.amount and last.currency_id == sub.currency_id:
                # The rate really paid, which includes the card's charges.
                cost = amount * last.amount_company / last.amount
            elif sub.currency_id.sudo().rate_ids:
                cost = sub.currency_id._convert(
                    amount, company_currency, sub.company_id, fields.Date.today())
            else:
                # Without a rate Odoo would count 20 USD as 20 INR.
                cost = 0.0
            sub.monthly_cost = cost / int(sub.cycle or 1)

    @api.depends('cycle')
    def _compute_reminder_days(self):
        for sub in self:
            sub.reminder_days = (
                SHORT_CYCLE_DAYS if sub.cycle in ('1', '2') else LONG_CYCLE_DAYS)

    @api.depends('next_renewal_date')
    @api.depends_context('tz')
    def _compute_days_left(self):
        today = fields.Date.context_today(self)
        for sub in self:
            sub.days_left = (
                (sub.next_renewal_date - today).days if sub.next_renewal_date else 0)

    @api.depends_context('uid')
    def _compute_can_manage(self):
        self.can_manage = self.env.user.has_group(GROUP_MANAGER)

    @api.constrains('reminder_days')
    def _check_reminder_days(self):
        for sub in self:
            sub._xn_reminder_steps()

    def _xn_reminder_steps(self):
        self.ensure_one()
        try:
            steps = {int(part) for part in (self.reminder_days or '').split(',')
                     if part.strip()}
        except ValueError:
            steps = {-1}
        if any(step < 0 or step > 365 for step in steps):
            raise ValidationError(_(
                "Reminder days must be numbers from 0 to 365 separated by commas, "
                "for example: 30, 15, 7"))
        return steps

    # -- Create and write ---------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        subs = super().create([self._xn_with_renewal_day(v) for v in vals_list])
        subs._xn_grant_access()
        return subs

    def write(self, vals):
        if not self.env.su and not self.env.user.has_group(GROUP_MANAGER):
            blocked = MANAGER_FIELDS & set(vals)
            if blocked:
                raise AccessError(_(
                    "Only a Subscriptions manager can change: %s",
                    ', '.join(self._fields[f]._description_string(self.env)
                              for f in sorted(blocked))))
        vals = self._xn_with_renewal_day(vals)
        # A moved date starts its reminders again, and its open to-do no
        # longer applies.
        moved = {}
        for field, reminded, kind in (
                ('next_renewal_date', 'renewal_reminded', 'renewal'),
                ('term_end_date', 'term_reminded', 'term'),
                ('resume_date', 'resume_reminded', 'resume')):
            if field in vals:
                new_date = fields.Date.to_date(vals[field])
                moved[reminded, kind] = self.filtered(lambda s: s[field] != new_date)
        res = super().write(vals)
        for (reminded, kind), subs in moved.items():
            if subs:
                subs._xn_todos(kind).unlink()
                super(XnSubscription, subs).write({reminded: NOT_REMINDED})
        if vals.get('state') in ('active', 'inactive'):
            # Resumed or stopped: the resume to-do no longer applies.
            self._xn_todos('resume').unlink()
            super(XnSubscription, self).write({'resume_reminded': NOT_REMINDED})
        todos = (self._xn_todos('renewal') | self._xn_todos('term')
                 | self._xn_todos('resume'))
        if vals.get('state') in ('inactive', 'paused'):
            # Paused keeps only its resume reminder, sent by the cron.
            (todos - self._xn_todos('resume')).unlink()
        elif 'responsible_id' in vals:
            self._xn_grant_access()
            if vals['responsible_id']:
                todos.with_context(mail_activity_quick_update=True).write(
                    {'user_id': vals['responsible_id']})
            else:
                todos.unlink()
        return res

    @api.model
    def _xn_with_renewal_day(self, vals):
        if vals.get('next_renewal_date') and 'renewal_day' not in vals:
            day = fields.Date.to_date(vals['next_renewal_date']).day
            return dict(vals, renewal_day=day)
        return vals

    def _xn_grant_access(self):
        """Give responsible people the group that shows them their own items."""
        group = self.env.ref(GROUP_USER).sudo()
        missing = self.sudo().responsible_id.filtered(
            lambda u: group not in u.groups_id)
        if missing:
            missing.write({'groups_id': [(4, group.id)]})
            _logger.info("xn_subscription: gave access to %s",
                         ', '.join(missing.mapped('login')))

    def _xn_following_renewal(self):
        """The renewal date one billing cycle after the current one."""
        self.ensure_one()
        start = self.next_renewal_date or fields.Date.context_today(self)
        # relativedelta(day=31) means the last day of a shorter month.
        return (start + relativedelta(months=int(self.cycle))
                + relativedelta(day=self.renewal_day or start.day))

    # -- Buttons ------------------------------------------------------------

    def action_record_payment(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Record Payment'),
            'res_model': 'xn.subscription.payment.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_subscription_id': self.id},
        }

    def action_view_seats(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'xn_subscription.action_xn_subscription_seat')
        action['domain'] = [('subscription_id', '=', self.id)]
        action['context'] = {'default_subscription_id': self.id,
                             'search_default_in_use': 1}
        return action

    # -- Reminders ----------------------------------------------------------

    @api.model
    def _xn_ops_user(self):
        user_id = self.env['ir.config_parameter'].sudo().get_param(
            'xn_subscription.ops_user_id') or ''
        user = self.env['res.users'].sudo().browse(
            int(user_id) if user_id.isdigit() else []).exists()
        return user.filtered('active')

    def _xn_todos(self, kind):
        return self.env['mail.activity'].sudo().search([
            ('res_model', '=', self._name),
            ('res_id', 'in', self.ids),
            ('activity_type_id', '=',
             self.env.ref('xn_subscription.mail_activity_%s' % kind).id),
        ])

    @api.model
    def _xn_stage(self, date, steps, today):
        """The reminder that is due: the smallest step reached, or -1, -2, ...
        for each week past the date. None when it is too early."""
        days = (date - today).days
        if days < 0:
            return -1 - (-days - 1) // 7
        return min((step for step in steps if days <= step), default=None)

    def _xn_remind(self, kind, date, today):
        """Create the to-do and return the row for the email."""
        self.ensure_one()
        owner = self.responsible_id.filtered('active')
        if owner and not self._xn_todos(kind):
            self.with_context(mail_activity_quick_update=True).activity_schedule(
                'xn_subscription.mail_activity_%s' % kind,
                date_deadline=date, user_id=owner.id,
                summary={
                    'renewal': _("Renew or cancel, then record the payment"),
                    'term': _("Decide whether to extend the commitment"),
                    'resume': _("Resume it, or set it to Not Active"),
                }[kind])
        return {
            'sub': self,
            'kind': kind,
            'date': format_date(self.env, date, date_format='dd MMM yyyy'),
            'days': (date - today).days,
            'owner': owner.name or _('Nobody'),
        }

    @api.model
    def _xn_cron_reminders(self, today=None):
        """One email per person with everything that reached a reminder day.

        The last step sent is kept on the record, so a missed day or a weekend
        is caught up on the next run and nothing is sent twice. The Operations
        Manager is included from 7 days before, and for items nobody owns.
        """
        today = today or fields.Date.context_today(self)
        if today.weekday() >= 5:
            return
        ops = self._xn_ops_user()
        by_user = defaultdict(list)
        for sub in self.sudo().search([('state', 'in', ('active', 'paused'))]):
            if sub.state == 'paused':
                checks = (('resume', 'resume_date', 'resume_reminded', RESUME_DAYS),)
            else:
                checks = (
                    ('renewal', 'next_renewal_date', 'renewal_reminded',
                     sub._xn_reminder_steps()),
                    ('term', 'term_end_date', 'term_reminded', TERM_DAYS))
            for kind, field, reminded, steps in checks:
                date = sub[field]
                stage = self._xn_stage(date, steps, today) if date else None
                if stage is None or stage >= sub[reminded]:
                    continue
                row = sub._xn_remind(kind, date, today)
                sub[reminded] = stage
                users = sub.responsible_id.filtered('active')
                if not users or row['days'] <= OPS_DAYS:
                    users |= ops
                if not users:
                    _logger.warning("xn_subscription: nobody to remind about %s",
                                    sub.name)
                for user in users:
                    by_user[user].append(row)
        for user, rows in by_user.items():
            self._xn_send_reminder(user, sorted(rows, key=lambda r: r['days']))
        _logger.info("xn_subscription: reminders sent to %s people", len(by_user))

    @api.model
    def _xn_send_reminder(self, user, rows):
        email = self.env['ir.config_parameter'].sudo().get_param(
            'xn_subscription.email_from') or DEFAULT_FROM
        body = self.env['ir.qweb']._render('xn_subscription.mail_body_reminder', {
            'user': user,
            'rows': rows,
            'base_url': self.get_base_url(),
            'action_id': self.env.ref('xn_subscription.action_xn_subscription_all').id,
        })
        if len(rows) == 1:
            subject = _("Renewal reminder: %s", rows[0]['sub'].name)
        else:
            subject = _("Renewal reminder: %s items", len(rows))
        self.env['mail.mail'].sudo().create({
            'subject': subject,
            'email_from': formataddr((_('Auditree Subscriptions'), email)),
            'recipient_ids': [(6, 0, user.partner_id.ids)],
            'body_html': body,
            'auto_delete': True,
        })
