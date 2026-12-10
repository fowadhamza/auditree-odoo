# -*- coding: utf-8 -*-
from odoo import api, fields, models, SUPERUSER_ID, _
from odoo.exceptions import UserError, ValidationError


class SurveySurvey(models.Model):
    """Anonymous surveys. See "Anonymous surveys" in README.md for the design:
    the invitation (named) and the answer (nameless) are two separate
    survey.user_input records with no stored link between them."""
    _inherit = 'survey.survey'

    xn_anonymous = fields.Boolean(
        string='Anonymous Answers',
        help="Names and emails are never saved with the answers. You can see who was "
             "invited and who has responded, but not who gave which answer. Cannot be "
             "changed once people have been invited or have answered: duplicate the "
             "survey instead.")
    xn_hide_sender = fields.Boolean(
        string='Hide Sender',
        help="Invitation emails come from the company instead of the person who "
             "clicks Share.")

    @api.onchange('xn_anonymous')
    def _onchange_xn_anonymous(self):
        if self.xn_anonymous:
            self.xn_hide_sender = True

    @api.depends('xn_anonymous')
    def _compute_is_attempts_limited(self):
        # An invitation already gives exactly one answer, and attempts cannot
        # be counted per person when answers have no person.
        super()._compute_is_attempts_limited()
        self.filtered('xn_anonymous').is_attempts_limited = False

    @api.constrains('xn_anonymous', 'certification', 'survey_type', 'is_attempts_limited')
    def _check_xn_anonymous(self):
        for survey in self.filtered('xn_anonymous'):
            if survey.certification:
                raise ValidationError(_("A certification needs the participant's name, so it cannot be anonymous."))
            if survey.survey_type == 'live_session':
                raise ValidationError(_("A live session cannot be anonymous."))
            if survey.is_attempts_limited:
                raise ValidationError(_("Attempts cannot be limited on an anonymous survey: each invitation already gives one answer."))

    def write(self, vals):
        if 'xn_anonymous' in vals:
            changed = self.filtered(lambda s: s.xn_anonymous != bool(vals['xn_anonymous']))
            # Switching on would leave named answers behind; switching off
            # would break the promise already made to the people invited.
            if changed and self.env['survey.user_input'].sudo().search_count(
                    [('survey_id', 'in', changed.ids), ('test_entry', '=', False)], limit=1):
                raise UserError(_(
                    "People have already been invited to this survey or have answered it, so "
                    "Anonymous Answers can no longer be changed. Duplicate the survey and "
                    "change it on the copy."))
        return super().write(vals)

    def action_start_session(self):
        if any(survey.xn_anonymous for survey in self):
            raise UserError(_("An anonymous survey cannot be run as a live session."))
        return super().action_start_session()

    def action_send_survey(self):
        """Open Share with our own message; certifications keep the stock one."""
        action = super().action_send_survey()
        template = self.env.ref('xn_survey_access.mail_template_survey_invite', raise_if_not_found=False)
        if template and not self.certification:
            action['context']['default_template_id'] = template.id
        return action

    # ------------------------------------------------------------
    # Creating invitations and answers
    # ------------------------------------------------------------

    def _create_answer(self, user=False, partner=False, email=False, test_entry=False,
                       check_attempts=True, **additional_vals):
        """Every invitation and answer is created through here.

        * answer to an anonymous survey: no name, no email, created by OdooBot;
        * invitation to one (xn_is_invitation, set by the Share wizard): named,
          but never holds answers;
        * invitation with a hidden sender: created by OdooBot too, because the
          invited employee can read "Created by" on their own invitation.
        """
        answers = self.env['survey.user_input']
        is_invitation = additional_vals.get('xn_is_invitation')
        for survey in self:
            if test_entry or not (survey.xn_anonymous or survey.xn_hide_sender):
                answers |= super(SurveySurvey, survey)._create_answer(
                    user=user, partner=partner, email=email, test_entry=test_entry,
                    check_attempts=check_attempts, **additional_vals)
                continue
            # What stock enforces on the create below, which runs as OdooBot.
            survey.check_access_rights('read')
            survey.check_access_rule('read')
            if not self.env.su:
                answers.check_access_rights('create')
                survey.check_access_rule('write')
            nameless = survey.xn_anonymous and not is_invitation
            who = {} if nameless else {'user': user, 'partner': partner, 'email': email}
            as_nobody = survey.with_user(SUPERUSER_ID).with_context(tracking_disable=True)
            answer = super(SurveySurvey, as_nobody)._create_answer(
                check_attempts=check_attempts, **who, **additional_vals)
            if nameless:
                answer._xn_blur_times()
            elif is_invitation:
                # Stock pre-fills "save as email / nickname" questions here.
                answer.user_input_line_ids.unlink()
            answers |= answer.with_env(self.env)
        return answers

    # ------------------------------------------------------------
    # Figures: invitations are not answers
    # ------------------------------------------------------------

    @api.depends('user_input_ids.xn_is_invitation')
    def _compute_survey_statistic(self):
        super()._compute_survey_statistic()
        UserInput = self.env['survey.user_input']
        for survey in self.filtered('xn_anonymous'):
            domain = [('survey_id', '=', survey._origin.id)]
            answers = domain + [('xn_is_invitation', '=', False)]
            done = UserInput.search_count(answers + [('state', '=', 'done')])
            total = sum(UserInput.search(answers).mapped('scoring_percentage'))
            survey.update({
                'answer_count': UserInput.search_count(domain + [('xn_is_invitation', '=', True)]),
                'answer_done_count': done,
                'answer_score_avg': total / (done or 1),
                'success_ratio': survey.success_count / (done or 1) * 100,
            })

    def action_survey_user_input(self):
        """Registered: who was invited and whether they have responded."""
        action = super().action_survey_user_input()
        if len(self) == 1 and self.xn_anonymous:
            action['domain'] = [('xn_is_invitation', '=', True)]
            action['display_name'] = _("Invited People")
        return action

    def action_survey_user_input_completed(self):
        """Participations: the answers, without names."""
        action = super().action_survey_user_input_completed()
        if len(self) == 1 and self.xn_anonymous:
            action['domain'] = [('xn_is_invitation', '=', False)]
        return action
