# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

GROUP = 'xn_partner_poll.group_xn_partner_poll'


@tagged('post_install', '-at_install')
class TestPoll(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.group = cls.env.ref(GROUP)
        cls.group.write({'users': [(5,)]})
        cls.users = [new_test_user(
            cls.env, login='xn_poll_%s' % i, email='p%s@example.com' % i,
            groups=GROUP) for i in range(4)]
        cls.outsider = new_test_user(cls.env, login='xn_poll_out', groups='base.group_user')

    def _poll(self, names='ABC', start=True):
        poll = self.env['xn.poll'].with_user(self.users[0]).create({
            'name': 'Office', 'option_ids': [(0, 0, {'name': n}) for n in names]})
        if start:
            poll.action_ask()
            poll.action_start_vote()
        return poll

    def _vote(self, poll, i, order):
        ids = {o.name: o.id for o in poll.option_ids}
        poll.with_user(self.users[i]).xn_submit_ballot([ids[n] for n in order])

    def _totals(self, poll):
        return {o.name: o.total for o in poll.option_ids}

    def test_lowest_total_wins(self):
        poll = self._poll()
        for i, order in enumerate(['ABC', 'BAC', 'ACB']):
            self._vote(poll, i, order)
            self.assertEqual(poll.state, 'vote')
            self.assertEqual(set(self._totals(poll).values()), {0})
        self._vote(poll, 3, 'BAC')
        self.assertEqual(poll.state, 'done')
        self.assertEqual(self._totals(poll), {'A': 6, 'B': 7, 'C': 11})
        self.assertEqual(poll.winner_ids.name, 'A')

    def test_tie(self):
        # All total 8, A and C have two 1st places each.
        poll = self._poll()
        for i, order in enumerate(['ABC', 'ABC', 'CBA', 'CBA']):
            self._vote(poll, i, order)
        self.assertEqual(self._totals(poll), {'A': 8, 'B': 8, 'C': 8})
        self.assertEqual(set(poll.winner_ids.mapped('name')), {'A', 'C'})
        self.assertIn('Tie', poll.result_note)

    def test_more_first_places_wins(self):
        # A: 1+1+1+4 = 7, B: 2+2+2+1 = 7
        poll = self._poll('ABCD')
        for i, order in enumerate(['ABCD', 'ABCD', 'ABCD', 'BCDA']):
            self._vote(poll, i, order)
        self.assertEqual(poll.winner_ids.name, 'A')
        self.assertIn('1st places', poll.result_note)

    def test_votes_are_secret(self):
        poll = self._poll()
        admin = self.env.ref('base.user_admin')
        admin.write({'groups_id': [(4, self.group.id)]})
        for i in range(4):
            self._vote(poll, i, 'ABC')
            for user in [*self.users, admin]:
                Vote = self.env['xn.poll.vote'].with_user(user)
                self.assertLessEqual(set(Vote.search([]).user_id.ids), {user.id})
                groups = Vote.read_group([], ['rank:sum'], ['user_id'])
                self.assertLessEqual({g['user_id'][0] for g in groups}, {user.id})
        vote = self.env['xn.poll.vote'].search([('user_id', '=', self.users[0].id)], limit=1)
        with self.assertRaises(AccessError):
            vote.with_user(self.users[1]).read(['rank'])
        with self.assertRaises(AccessError):
            vote.with_user(self.users[0]).write({'rank': 9})
        ballot = poll.with_user(admin).xn_get_ballot()
        self.assertEqual({o['rank'] for o in ballot}, {0})

    def test_change_vote(self):
        poll = self._poll()
        self._vote(poll, 1, 'ABC')
        self._vote(poll, 1, 'CBA')
        ranks = {o['name']: o['rank'] for o in poll.with_user(self.users[1]).xn_get_ballot()}
        self.assertEqual(ranks, {'C': 1, 'B': 2, 'A': 3})
        self.assertEqual(len(poll.waiting_ids), 3)

    def test_bad_ballots(self):
        poll = self._poll()
        ids = poll.option_ids.ids
        for bad in (ids[:2], ids + ids[:1], [ids[0], ids[0], ids[1]]):
            with self.assertRaises(ValidationError):
                poll.with_user(self.users[1]).xn_submit_ballot(bad)
        late = new_test_user(self.env, login='xn_poll_late', groups=GROUP)
        with self.assertRaises(AccessError):
            poll.with_user(late).xn_submit_ballot(ids)

    def test_close_early(self):
        poll = self._poll()
        self._vote(poll, 0, 'ABC')
        self._vote(poll, 1, 'ABC')
        with self.assertRaises(UserError):
            poll.action_close()
        self._vote(poll, 2, 'BAC')
        with self.assertRaises(AccessError):
            poll.with_user(self.users[1]).action_close()
        poll.action_close()
        self.assertEqual(poll.winner_ids.name, 'A')
        with self.assertRaises(UserError):
            self._vote(poll, 3, 'CBA')

    def test_suggestions(self):
        poll = self._poll(start=False)
        other = poll.with_user(self.users[1])
        with self.assertRaises(AccessError):
            other.read(['name'])
        poll.action_ask()
        other.invalidate_recordset()
        other.write({'option_ids': [(0, 0, {'name': 'D'})]})
        mine = other.option_ids.filtered(lambda o: o.name == 'D')
        self.assertEqual(mine.user_id, self.users[1])
        mine.name = 'E'
        with self.assertRaises(AccessError):
            other.option_ids[0].name = 'X'
        with self.assertRaises(AccessError):
            other.option_ids[0].unlink()
        with self.assertRaises(AccessError):
            other.name = 'Other question'
        with self.assertRaises(ValidationError):
            other.write({'option_ids': [(0, 0, {'name': ' a '})]})
        with self.assertRaises(AccessError):
            other.action_start_vote()
        poll.action_start_vote()
        with self.assertRaises(UserError):
            self.env['xn.poll.option'].with_user(self.users[1]).create(
                {'poll_id': poll.id, 'name': 'Late'})
        with self.assertRaises(UserError):
            mine.unlink()

    def test_no_shortcuts(self):
        poll = self.env['xn.poll'].with_user(self.users[0]).create(
            {'name': 'Q', 'state': 'done', 'result_note': 'fake'})
        self.assertEqual((poll.state, poll.result_note), ('draft', False))
        with self.assertRaises(AccessError):
            poll.write({'state': 'done'})
        with self.assertRaises(AccessError):
            self.env['xn.poll'].with_user(self.outsider).search([])

    def test_needs_three_partners(self):
        self.group.write({'users': [(3, self.users[2].id), (3, self.users[3].id)]})
        poll = self._poll(start=False)
        poll.action_ask()
        with self.assertRaises(UserError):
            poll.action_start_vote()

    def test_emails(self):
        Mail = self.env['mail.mail']
        before = Mail.search([])
        poll = self._poll()
        self.assertEqual(len(Mail.search([]) - before), 6)
        for i in range(4):
            self._vote(poll, i, 'ABC')
        mails = Mail.search([]) - before
        self.assertEqual(len(mails.filtered(lambda m: 'result' in m.subject)), 4)
        for mail in mails:
            self.assertNotIn('Office', mail.subject + mail.body_html)
            self.assertNotIn('wins', mail.body_html)
