# -*- coding: utf-8 -*-
import uuid

from odoo import api, fields, models, SUPERUSER_ID, _
from odoo.exceptions import AccessError
from odoo.tools import consteq
from odoo.tools.misc import hmac


class SurveyUserInput(models.Model):
    _inherit = 'survey.user_input'

    # Respondents have no access to survey.survey. Related fields are
    # computed as superuser, so these give them the survey's title and
    # description without opening the survey record itself.
    xn_survey_title = fields.Char(related='survey_id.title', string='Survey Title')
    xn_survey_description = fields.Html(related='survey_id.description', string='Survey Description')
    xn_anonymous = fields.Boolean(related='survey_id.xn_anonymous', string='Anonymous Survey')
    xn_is_expired = fields.Boolean(compute='_compute_xn_is_expired', string='Expired')
    xn_is_invitation = fields.Boolean(
        string='Invitation Only', readonly=True, copy=False,
        help="Invitation to an anonymous survey: shows who was invited and whether they "
             "have responded. The answers are in a separate record without a name.")

    @api.depends('deadline', 'state')
    def _compute_xn_is_expired(self):
        now = fields.Datetime.now()
        for answer in self:
            answer.xn_is_expired = bool(
                answer.state != 'done' and answer.deadline and answer.deadline < now)

    @api.depends('survey_id')
    def _compute_display_name(self):
        # _rec_name is survey_id; reading its name as a respondent would raise.
        for answer in self:
            answer.display_name = answer.sudo().survey_id.display_name or ''

    def action_xn_open_survey(self):
        """Open the respondent's own survey: fill it in, or review it once done."""
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if self.partner_id != self.env.user.partner_id:
            raise AccessError(_("You can only open surveys assigned to you."))
        answer = self.sudo()
        if answer.state == 'done' and not answer.xn_is_invitation:
            url = '%s&review=True' % answer.get_print_url()
        else:
            # A completed invitation lands on the "already submitted" page:
            # nobody, the respondent included, can find the answers from it.
            url = answer.get_start_url()
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'new'}

    # ------------------------------------------------------------
    # Anonymous answers (see README.md)
    # ------------------------------------------------------------

    def _xn_is_nameless(self):
        """Answer to an anonymous survey, as opposed to the invitation to it
        or somebody testing the questionnaire."""
        self.ensure_one()
        return (self.survey_id.xn_anonymous
                and not self.xn_is_invitation and not self.test_entry)

    def _xn_as_nobody(self):
        """Same records, writing as OdooBot: sudo() alone would keep the
        employee in Created by / Last Updated by on the answer and its lines."""
        return self.with_user(SUPERUSER_ID).with_context(tracking_disable=True)

    def _xn_answer_token(self):
        """Access token of the answer started from this invitation.

        Derived with the database secret, not stored: the employee can leave
        and resume from any browser, while nothing in the database links the
        two records. Replaced by a random token on submission, after which the
        link cannot be recomputed either."""
        self.ensure_one()
        return hmac(self.env(su=True), 'xn_survey_access-answer', self.access_token)

    def _xn_find_invitation(self):
        """The open invitation a nameless answer was started from, if any
        (none when it came from a public link)."""
        self.ensure_one()
        invitations = self.sudo().search([
            ('survey_id', '=', self.survey_id.id),
            ('xn_is_invitation', '=', True),
            ('state', '!=', 'done'),
        ])
        return next((i for i in invitations
                     if consteq(i._xn_answer_token(), self.access_token)), self.browse())

    def _xn_blur_times(self):
        """Keep only the day on nameless answers, so an answer cannot be
        matched to a person by when it was started or sent. The start time
        stays exact while a time-limited survey is being filled in."""
        if not self:
            return
        self.env.flush_all()
        self.env.cr.execute("""
            UPDATE survey_user_input i
               SET create_date = date_trunc('day', i.create_date),
                   write_date = date_trunc('day', i.write_date),
                   end_datetime = date_trunc('day', i.end_datetime),
                   start_datetime = CASE WHEN i.state = 'done' OR s.is_time_limited IS NOT TRUE
                                         THEN date_trunc('day', i.start_datetime)
                                         ELSE i.start_datetime END
              FROM survey_survey s
             WHERE s.id = i.survey_id AND i.id = ANY(%s)
        """, (self.ids,))
        self.env.cr.execute("""
            UPDATE survey_user_input_line
               SET create_date = date_trunc('day', create_date),
                   write_date = date_trunc('day', write_date)
             WHERE user_input_id = ANY(%s)
        """, (self.ids,))
        self.invalidate_recordset(['create_date', 'write_date', 'start_datetime', 'end_datetime'])
        self.env['survey.user_input.line'].invalidate_model(['create_date', 'write_date'])

    def write(self, vals):
        """Never let a name in: questions flagged "save as email / nickname"
        write what was typed onto the answer."""
        identity = {'partner_id', 'email', 'nickname'} & set(vals)
        if identity:
            nameless = self.filtered(lambda a: a._xn_is_nameless())
            if nameless:
                rest = {k: v for k, v in vals.items() if k not in identity}
                if rest:
                    super(SurveyUserInput, nameless).write(rest)
                return super(SurveyUserInput, self - nameless).write(vals)
        return super().write(vals)

    def _mark_in_progress(self):
        super()._mark_in_progress()
        self.filtered(lambda a: a._xn_is_nameless())._xn_blur_times()

    def _mark_done(self):
        res = super()._mark_done()
        for answer in self.filtered(lambda a: a._xn_is_nameless()):
            invitation = answer._xn_find_invitation()
            if invitation:
                # SQL: an ORM write would stamp the invitation with the moment
                # (and the user) of the submission.
                self.env.flush_all()
                self.env.cr.execute(
                    "UPDATE survey_user_input SET state = 'done' WHERE id = %s", (invitation.id,))
                invitation.invalidate_recordset(['state'])
                answer.access_token = str(uuid.uuid4())
            answer._xn_blur_times()
        return res

    def _notify_new_participation_subscribers(self):
        # "Someone just participated", next to the list of who has responded,
        # would point at the person.
        return super(SurveyUserInput, self.filtered(
            lambda a: not a._xn_is_nameless()))._notify_new_participation_subscribers()
