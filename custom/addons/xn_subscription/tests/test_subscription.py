# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestSubscription(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True,
                                       no_reset_password=True))
        cls.Sub = cls.env['xn.subscription']
        # Real subscriptions in the database must not join the reminders.
        cls.Sub.search([]).write({'state': 'inactive'})
        cls.owner = new_test_user(cls.env, 'xn_sub_owner', email='o@example.com')
        cls.other = new_test_user(cls.env, 'xn_sub_other', email='x@example.com')
        cls.ops = new_test_user(
            cls.env, 'xn_sub_ops', email='ops@example.com',
            groups='xn_subscription.group_xn_subscription_manager')
        cls.env['ir.config_parameter'].set_param(
            'xn_subscription.ops_user_id', cls.ops.id)
        cls.foreign = cls.env['res.currency'].create({'name': 'XQT', 'symbol': 'Q'})

    def _sub(self, **vals):
        return self.Sub.create({
            'name': 'Tool', 'responsible_id': self.owner.id, 'cycle': '12',
            'price': 1200, 'next_renewal_date': date(2027, 3, 31), **vals})

    def _pay(self, sub, user=None, **vals):
        wizard = self.env['xn.subscription.payment.wizard'].with_user(
            user or self.env.user).create({'subscription_id': sub.id, **vals})
        wizard.action_confirm()
        return sub.payment_ids.sorted('id')[-1]

    def _run(self, day):
        """Run the reminders and return {partner: body} of the emails sent."""
        Mail = self.env['mail.mail']
        before = Mail.search([], order='id desc', limit=1).id or 0
        self.Sub._xn_cron_reminders(day)
        mails = Mail.search([('id', '>', before)])
        return {m.recipient_ids: m.body_html for m in mails}

    # -- Reminders --

    def test_yearly_reminders(self):
        sub = self._sub()  # Wednesday 31 Mar 2027
        due = sub.next_renewal_date
        owner, ops = self.owner.partner_id, self.ops.partner_id
        self.assertFalse(self._run(date(2027, 2, 26)))
        self.assertEqual(set(self._run(due - timedelta(days=30))), {owner})
        self.assertFalse(self._run(due - timedelta(days=29)))
        self.assertEqual(set(self._run(due - timedelta(days=15))), {owner})
        self.assertEqual(set(self._run(due - timedelta(days=7))), {owner, ops})
        self.assertFalse(self._run(due))
        # Not recorded: the day after, then weekly.
        self.assertEqual(set(self._run(due + timedelta(days=1))), {owner, ops})
        self.assertFalse(self._run(due + timedelta(days=2)))
        self.assertEqual(set(self._run(due + timedelta(days=8))), {owner, ops})
        self.assertEqual(len(sub._xn_todos('renewal')), 1)

    def test_weekend_is_caught_up(self):
        sub = self._sub(cycle='1', next_renewal_date=date(2027, 3, 13))
        self.assertEqual(sub.reminder_days, '7')
        self.assertFalse(self._run(date(2027, 3, 6)))  # Saturday
        self.assertIn(self.owner.partner_id, self._run(date(2027, 3, 8)))

    def test_one_email_per_person(self):
        self._sub(name='First')
        self._sub(name='Second')
        bodies = self._run(date(2027, 3, 1))
        self.assertEqual(len(bodies), 1)
        body = bodies[self.owner.partner_id]
        self.assertIn('First', body)
        self.assertIn('Second', body)

    def test_nobody_responsible_goes_to_ops(self):
        self._sub(responsible_id=False)
        self.assertEqual(set(self._run(date(2027, 3, 1))), {self.ops.partner_id})

    def test_inactive_and_archived_are_silent(self):
        sub = self._sub()
        self._run(date(2027, 3, 1))
        self.assertTrue(sub._xn_todos('renewal'))
        sub.state = 'inactive'
        self.assertFalse(sub._xn_todos('renewal'))
        self._sub(active=False)
        self.assertFalse(self._run(date(2027, 3, 25)))

    def test_commitment_end(self):
        sub = self._sub(cycle='1', next_renewal_date=date(2027, 9, 8),
                        term_end_date=date(2027, 9, 3))
        body = self._run(date(2027, 8, 4))[self.owner.partner_id]
        self.assertIn('commitment ends', body)
        self.assertTrue(sub._xn_todos('term'))
        self.assertFalse(sub._xn_todos('renewal'))
        sub.term_end_date = date(2028, 9, 3)
        self.assertFalse(sub._xn_todos('term'))

    def test_paused_reminds_only_to_resume(self):
        sub = self._sub(resume_date=date(2027, 5, 10))  # a Monday
        self._run(date(2027, 3, 1))
        self.assertTrue(sub._xn_todos('renewal'))
        sub.state = 'paused'
        self.assertFalse(sub._xn_todos('renewal'))
        # The renewal date passes in silence.
        self.assertFalse(self._run(date(2027, 3, 25)))
        self.assertFalse(self._run(date(2027, 4, 1)))
        self.assertFalse(self._run(date(2027, 4, 30)))
        body = self._run(date(2027, 5, 3))[self.owner.partner_id]
        self.assertIn('due to resume', body)
        self.assertTrue(sub._xn_todos('resume'))
        self.assertFalse(self._run(date(2027, 5, 4)))
        # Still paused after the date: weekly.
        self.assertIn('still paused', self._run(date(2027, 5, 11))[self.owner.partner_id])
        sub.state = 'active'
        self.assertFalse(sub._xn_todos('resume'))
        self.assertEqual(sub.resume_reminded, 9999)

    def test_paused_without_date_is_silent(self):
        sub = self._sub()
        sub.state = 'paused'
        self.assertFalse(self._run(date(2027, 3, 25)))
        self.assertFalse(self._run(date(2027, 4, 12)))

    def test_moving_resume_date_restarts_reminder(self):
        sub = self._sub(state='paused', resume_date=date(2027, 5, 10))
        self._run(date(2027, 5, 3))
        self.assertTrue(sub._xn_todos('resume'))
        sub.resume_date = date(2027, 8, 10)
        self.assertFalse(sub._xn_todos('resume'))
        self.assertIn(self.owner.partner_id, self._run(date(2027, 8, 3)))

    def test_three_year_cycle(self):
        sub = self._sub(cycle='36', price=30727.20, next_renewal_date=date(2026, 12, 30))
        self.assertAlmostEqual(sub.monthly_cost, 853.53, places=2)
        self.assertEqual(sub._xn_following_renewal(), date(2029, 12, 30))
        self.assertEqual(sub.reminder_days, '30, 15, 7')

    def test_bad_reminder_days(self):
        with self.assertRaises(ValidationError):
            self._sub(reminder_days='30, soon')

    # -- Payments --

    def test_payment_moves_renewal_and_closes_todo(self):
        sub = self._sub()
        self._run(date(2027, 3, 24))
        payment = self._pay(sub, user=self.owner, amount=1500)
        self.assertEqual(sub.next_renewal_date, date(2028, 3, 31))
        self.assertEqual(sub.price, 1500)
        self.assertEqual(payment.renewal_date, date(2027, 3, 31))
        self.assertEqual(payment.amount_company, 1500)
        self.assertFalse(sub._xn_todos('renewal'))
        self.assertFalse(self._run(date(2027, 4, 1)))
        self.assertTrue(self._run(date(2028, 3, 1)))

    def test_month_end_does_not_drift(self):
        sub = self._sub(cycle='1', next_renewal_date=date(2027, 1, 31))
        self._pay(sub)
        self.assertEqual(sub.next_renewal_date, date(2027, 2, 28))
        self._pay(sub)
        self.assertEqual(sub.next_renewal_date, date(2027, 3, 31))

    def test_extra_charge_keeps_renewal(self):
        sub = self._sub(pricing='seat', cycle='1', price=1770, seats_purchased=32)
        self._pay(sub, is_renewal=False, amount=757.56)
        self.assertEqual(sub.next_renewal_date, date(2027, 3, 31))
        self.assertEqual(sub.price, 1770)
        self.assertEqual(sub.monthly_cost, 56640)

    def test_seat_renewal_form(self):
        sub = self._sub(pricing='seat', cycle='1', price=1770, seats_purchased=33)
        form = Form(self.env['xn.subscription.payment.wizard'].with_context(
            default_subscription_id=sub.id))
        self.assertEqual(form.amount, 58410)
        form.seats = 36
        self.assertEqual(form.amount, 63720)
        form.save().action_confirm()
        self.assertEqual(sub.seats_purchased, 36)
        self.assertEqual(sub.price, 1770)
        self.assertEqual(sub.monthly_cost, 63720)

    def test_usage_uses_last_invoice(self):
        sub = self._sub(pricing='usage', cycle='1', price=0)
        self.assertEqual(sub.monthly_cost, 0)
        with self.assertRaises(UserError):
            self._pay(sub)
        self._pay(sub, amount=5144)
        self.assertEqual(sub.monthly_cost, 5144)

    def test_foreign_currency(self):
        sub = self._sub(currency_id=self.foreign.id, price=20, cycle='1')
        self.assertEqual(sub.monthly_cost, 0, "no rate: not counted as 20 INR")
        with self.assertRaises(UserError):
            self._pay(sub)
        self._pay(sub, amount_company=1900)
        self.assertEqual(sub.monthly_cost, 1900)

    def test_yearly_cost_per_month(self):
        self.assertEqual(self._sub().monthly_cost, 100)

    # -- Seats --

    def test_seats(self):
        employee = self.env['hr.employee'].create(
            {'name': 'Seat Holder', 'work_email': 'seat_holder@example.com'})
        sub = self._sub(seats_purchased=2, seat_ids=[
            Command.create({'account': 'Seat_Holder@example.com '}),
            Command.create({'account': 'shared@example.com'}),
        ])
        seat = sub.seat_ids.filtered('employee_id')
        self.assertEqual(seat.employee_id, employee)
        self.assertEqual((sub.seats_used, sub.seats_available), (2, 0))
        with self.assertRaises(ValidationError):
            sub.seat_ids.create(
                {'subscription_id': sub.id, 'account': 'SHARED@example.com'})
        # Leaving does not free the seat, IT does.
        employee.active = False
        self.assertTrue(seat.employee_left)
        held = self.env['xn.subscription.seat'].search(
            [('subscription_id', '=', sub.id), ('employee_id.active', '=', False)])
        self.assertEqual(held, seat)
        seat.action_free()
        self.assertEqual((sub.seats_used, sub.seats_available), (1, 1))

    # -- Access --

    def test_access(self):
        with self.assertRaises(AccessError):
            self.Sub.with_user(self.other).search([])
        sub = self._sub()
        self.assertTrue(
            self.owner.has_group('xn_subscription.group_xn_subscription_user'))
        mine = sub.with_user(self.owner)
        mine.write({'account_email': 'a@example.com'})
        with self.assertRaises(AccessError):
            mine.write({'responsible_id': self.other.id})
        with self.assertRaises(AccessError):
            mine.create({'name': 'New'})
        self._pay(sub, user=self.owner)
        # Another responsible person sees only their own.
        theirs = self._sub(name='Theirs', responsible_id=self.other.id)
        self.assertEqual(self.Sub.with_user(self.other).search([]), theirs)
        self.assertFalse(self.env['xn.subscription.payment'].with_user(
            self.other).search([]))
        with self.assertRaises(AccessError):
            self._pay(sub, user=self.other, amount=1)
        self.assertIn(sub, self.Sub.with_user(self.ops).search([]))

    def test_responsible_form_saves(self):
        """The whole form must be usable without manager rights."""
        sub = self._sub()
        with Form(sub.with_user(self.owner)) as form:
            form.auto_renew = True
        self.assertTrue(sub.auto_renew)

    def test_handover_moves_todo(self):
        sub = self._sub()
        self._run(date(2027, 3, 1))
        sub.with_user(self.ops).responsible_id = self.other
        self.assertEqual(sub._xn_todos('renewal').user_id, self.other)

    # -- Vendor --

    def test_billing_company_lists_companies_only(self):
        """Employees and users have contacts too; they must not be offered."""
        vendor = self.env['res.partner'].create({'name': 'XQ Billing Pte Ltd', 'is_company': True})
        domain = self.Sub._fields['vendor_id'].domain
        offered = self.env['res.partner'].search(domain + [('id', 'in', (vendor | self.owner.partner_id).ids)])
        self.assertEqual(offered, vendor)

    def test_vendor_name_is_searchable_and_editable(self):
        sub = self._sub(vendor_name='Microsoft')
        self.assertEqual(self.Sub.search([('vendor_name', 'ilike', 'micro'), ('id', '=', sub.id)]), sub)
        with Form(sub.with_user(self.owner)) as form:
            form.vendor_name = 'Microsoft (via reseller)'
        self.assertEqual(sub.vendor_name, 'Microsoft (via reseller)')
