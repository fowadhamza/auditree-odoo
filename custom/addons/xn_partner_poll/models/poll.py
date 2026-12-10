# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import email_normalize, formataddr

GROUP = 'xn_partner_poll.group_xn_partner_poll'
DEFAULT_FROM = 'hr@auditree.com'
# With two ballots, subtracting your own ranks from the totals shows the other.
MIN_BALLOTS = 3
OPEN_STATES = ('draft', 'suggest')


class XnPoll(models.Model):
    _name = 'xn.poll'
    _description = 'Partner Poll'
    _order = 'id desc'

    name = fields.Char(string='Question', required=True)
    description = fields.Text(string='Details')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('suggest', 'Suggestions'),
        ('vote', 'Voting'),
        ('done', 'Closed'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', required=True, readonly=True, copy=False)
    user_id = fields.Many2one(
        'res.users', string='Started By', required=True, readonly=True,
        copy=False, default=lambda self: self.env.user)
    option_ids = fields.One2many('xn.poll.option', 'poll_id', string='Options')
    voter_ids = fields.Many2many(
        'res.users', string='Voters', readonly=True, copy=False,
        help="The partners at the moment voting started.")
    winner_ids = fields.Many2many(
        'xn.poll.option', 'xn_poll_winner_rel', 'poll_id', 'option_id',
        string='Winner', readonly=True, copy=False)
    result_note = fields.Char(string='Result', readonly=True, copy=False)
    is_owner = fields.Boolean(compute='_compute_is_owner')
    waiting_ids = fields.Many2many(
        'res.users', string='Waiting For', compute='_compute_voting')
    can_vote = fields.Boolean(compute='_compute_voting')
    can_close = fields.Boolean(compute='_compute_voting')

    @api.depends('user_id')
    @api.depends_context('uid')
    def _compute_is_owner(self):
        for poll in self:
            poll.is_owner = poll.user_id == self.env.user

    @api.depends('state', 'voter_ids')
    @api.depends_context('uid')
    def _compute_voting(self):
        """Who has voted is visible to all partners; what they voted is not."""
        for poll in self:
            voting = poll.state == 'vote'
            voted = poll._xn_voted()
            poll.waiting_ids = poll.voter_ids - voted if voting else False
            poll.can_vote = voting and self.env.user in poll.voter_ids
            poll.can_close = (voting and poll.user_id == self.env.user
                              and len(voted) >= MIN_BALLOTS)

    def _xn_voted(self):
        return self.env['xn.poll.vote'].sudo().search(
            [('poll_id', 'in', self.ids)]).user_id

    # ------------------------------------------------------------------
    # Who may change what. The buttons write with sudo after their checks.
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            allowed = {'name', 'description', 'option_ids'}
            vals_list = [{k: v for k, v in vals.items() if k in allowed}
                         for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if set(vals) - {'name', 'description', 'option_ids'}:
                raise AccessError(_("Use the buttons on the poll."))
            for poll in self:
                if poll.state not in OPEN_STATES:
                    raise UserError(_("The poll can no longer be changed."))
                if poll.user_id != self.env.user and set(vals) - {'option_ids'}:
                    raise AccessError(_(
                        "Only %s can change the question.", poll.user_id.name))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_check(self):
        for poll in self:
            if not self.env.su and poll.user_id != self.env.user:
                raise AccessError(_("Only the person who started a poll can delete it."))
            if poll.state not in ('draft', 'cancel'):
                raise UserError(_("Only a draft or cancelled poll can be deleted."))

    def _xn_lock(self):
        """Check access and take the row.

        The UPDATE makes a second request at the same moment fail and be
        retried by Odoo, so two last votes cannot miss each other.
        """
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.env.cr.execute(
            "UPDATE xn_poll SET write_date = now() at time zone 'UTC' WHERE id = %s",
            (self.id,))
        self.invalidate_recordset()

    def _xn_check_owner(self, *states):
        self._xn_lock()
        if self.user_id != self.env.user:
            raise AccessError(_("Only %s can do this.", self.user_id.name))
        if self.state not in states:
            raise UserError(_("The poll has moved on. Reload the page."))

    # ------------------------------------------------------------------
    # Steps
    # ------------------------------------------------------------------
    @api.model
    def _xn_partners(self):
        return self.env.ref(GROUP).sudo().users.filtered(
            lambda u: u.active and not u.share)

    def action_ask(self):
        self._xn_check_owner('draft')
        self.sudo().state = 'suggest'
        self._xn_mail(self._xn_partners() - self.env.user,
                      _("Partner poll: add your suggestions"), 'suggest')

    def action_start_vote(self):
        self._xn_check_owner('suggest')
        if len(self.option_ids) < 2:
            raise UserError(_("Add at least two options first."))
        voters = self._xn_partners()
        if len(voters) < MIN_BALLOTS:
            raise UserError(_(
                "At least %s partners are needed, otherwise the totals would "
                "show how someone voted.", MIN_BALLOTS))
        self.sudo().write({'state': 'vote', 'voter_ids': [(6, 0, voters.ids)]})
        self._xn_mail(voters - self.env.user,
                      _("Partner poll: please vote"), 'vote')

    def action_close(self):
        self._xn_check_owner('vote')
        if len(self._xn_voted()) < MIN_BALLOTS:
            raise UserError(_(
                "At least %s partners must vote first, otherwise the totals "
                "would show how someone voted.", MIN_BALLOTS))
        self._xn_close()

    def action_cancel(self):
        self._xn_check_owner('draft', 'suggest', 'vote')
        self.sudo().state = 'cancel'

    # ------------------------------------------------------------------
    # Ballot (called by the widget)
    # ------------------------------------------------------------------
    def xn_get_ballot(self):
        """The options with my own rank, 0 when I have not voted."""
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        mine = {v.option_id.id: v.rank for v in self.env['xn.poll.vote'].search(
            [('poll_id', '=', self.id), ('user_id', '=', self.env.uid)])}
        return [{'id': o.id, 'name': o.name, 'note': o.note or '',
                 'rank': mine.get(o.id, 0)}
                for o in self.option_ids]

    def xn_submit_ballot(self, option_ids):
        """Save my ranking: option ids from favourite (1) to least wanted."""
        self._xn_lock()
        if self.state != 'vote':
            raise UserError(_("Voting is not open."))
        if self.env.user not in self.voter_ids:
            raise AccessError(_("You are not a voter in this poll."))
        if sorted(option_ids) != sorted(self.option_ids.ids):
            raise ValidationError(_("Rank every option once."))
        Vote = self.env['xn.poll.vote'].sudo()
        Vote.search([('poll_id', '=', self.id),
                     ('user_id', '=', self.env.uid)]).unlink()
        Vote.create([{
            'poll_id': self.id, 'option_id': option_id,
            'user_id': self.env.uid, 'rank': rank,
        } for rank, option_id in enumerate(option_ids, 1)])
        self.invalidate_recordset()
        if not self.voter_ids - self._xn_voted():
            self._xn_close()
        return True

    def _xn_close(self):
        """Lowest total wins; equal totals go to the one with more 1st places."""
        poll = self.sudo()
        total, first = defaultdict(int), defaultdict(int)
        for vote in self.env['xn.poll.vote'].sudo().search([('poll_id', '=', poll.id)]):
            total[vote.option_id] += vote.rank
            first[vote.option_id] += vote.rank == 1
        key = {o: (total[o], -first[o]) for o in poll.option_ids}
        for option in poll.option_ids:
            option.write({
                'total': total[option],
                'position': 1 + sum(k < key[option] for k in key.values()),
            })
        winners = poll.option_ids.filtered(lambda o: o.position == 1)
        names = ', '.join(winners.mapped('name'))
        if len(winners) > 1:
            note = _("Tie between %s. The partners decide.", names)
        elif list(total.values()).count(min(total.values())) > 1:
            note = _("%s wins: equal lowest total, but more 1st places.", names)
        else:
            note = _("%s wins with the lowest total.", names)
        poll.write({
            'state': 'done',
            'winner_ids': [(6, 0, winners.ids)],
            'result_note': note,
        })
        poll._xn_mail(poll.voter_ids, _("Partner poll: the result is in"), 'done')

    def _xn_mail(self, users, subject, step):
        """One email per partner with a link only.

        Copies stay in the shared sender mailbox, so no question or result.
        """
        self.ensure_one()
        sender = email_normalize(self.env['ir.config_parameter'].sudo().get_param(
            'xn_partner_poll.email_from') or '') or DEFAULT_FROM
        url = '%s/web#id=%s&model=xn.poll&view_type=form&action=%s' % (
            self.get_base_url(), self.id,
            self.env.ref('xn_partner_poll.action_xn_poll').id)
        for user in users.sudo():
            body = self.env['ir.qweb'].sudo()._render('xn_partner_poll.mail_body', {
                'poll': self.sudo(), 'user': user, 'step': step, 'url': url,
            })
            self.env['mail.mail'].sudo().create({
                'subject': subject,
                'email_from': formataddr((_('Auditree Partner Polls'), sender)),
                'recipient_ids': [(6, 0, user.partner_id.ids)],
                'body_html': body,
                'auto_delete': True,
            })


class XnPollOption(models.Model):
    _name = 'xn.poll.option'
    _description = 'Partner Poll Option'
    _order = 'position, id'

    poll_id = fields.Many2one(
        'xn.poll', required=True, ondelete='cascade', index=True, readonly=True)
    name = fields.Char(string='Option', required=True)
    note = fields.Char(string='Reason or Note')
    user_id = fields.Many2one(
        'res.users', string='Suggested By', required=True, readonly=True,
        default=lambda self: self.env.user)
    total = fields.Integer(readonly=True, copy=False, group_operator=False)
    position = fields.Integer(readonly=True, copy=False, group_operator=False)
    can_edit = fields.Boolean(compute='_compute_can_edit')

    @api.depends('user_id', 'poll_id.user_id', 'poll_id.state')
    @api.depends_context('uid')
    def _compute_can_edit(self):
        for option in self:
            option.can_edit = (
                option.poll_id.state in OPEN_STATES
                and self.env.user in (option.user_id | option.poll_id.user_id))

    @api.constrains('name', 'poll_id')
    def _check_name(self):
        for poll in self.poll_id:
            names = [' '.join(o.name.lower().split()) for o in poll.option_ids]
            if len(names) != len(set(names)):
                raise ValidationError(_("This option is already on the list."))

    def _xn_check_mine(self):
        if self.env.su:
            return
        for option in self:
            if option.poll_id.state not in OPEN_STATES:
                raise UserError(_("The list of options is locked."))
            if not option.can_edit:
                raise AccessError(_("You can only change your own suggestions."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            vals_list = [
                {k: v for k, v in vals.items() if k in ('poll_id', 'name', 'note')}
                for vals in vals_list]
        options = super().create(vals_list)
        options._xn_check_mine()
        return options

    def write(self, vals):
        if not self.env.su and set(vals) - {'name', 'note'}:
            raise AccessError(_("Only the option and its note can be changed."))
        self._xn_check_mine()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_check(self):
        self._xn_check_mine()


class XnPollVote(models.Model):
    """One rank. Read only, and only your own (see the global record rule).

    Written by xn_submit_ballot with sudo. Never add these rows, or anything
    computed per voter, to a view, an export or an email.
    """
    _name = 'xn.poll.vote'
    _description = 'Partner Poll Vote'
    _order = 'poll_id, rank'
    _rec_name = 'option_id'

    poll_id = fields.Many2one('xn.poll', required=True, ondelete='cascade', index=True)
    option_id = fields.Many2one('xn.poll.option', required=True, ondelete='cascade')
    user_id = fields.Many2one('res.users', required=True, ondelete='cascade')
    rank = fields.Integer(required=True, group_operator=False)

    _sql_constraints = [
        ('option_user_uniq', 'unique(option_id, user_id)', 'An option is ranked once.'),
        ('rank_user_uniq', 'unique(poll_id, user_id, rank)', 'A rank is used once.'),
    ]
