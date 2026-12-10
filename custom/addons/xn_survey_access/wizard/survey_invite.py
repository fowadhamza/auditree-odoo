# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, models, _
from odoo.exceptions import UserError


class SurveyInvite(models.TransientModel):
    _inherit = 'survey.invite'

    @api.onchange('template_id')
    def _onchange_xn_template_subject(self):
        """Stock fills in the body from the template but never the subject.
        Subjects with placeholders would show as code in the window."""
        subject = self.template_id.subject
        if subject and '{{' not in subject:
            self.subject = subject

    def action_invite(self):
        """HR may replace the whole message with its own text. Without the
        button the email would have no link to the survey, so put it back."""
        self.ensure_one()
        if 'get_start_url' not in (self.body or ''):
            self.body = Markup('%s%s') % (
                Markup(self.body or ''),
                Markup('<p style="margin: 16px 0px;"><a t-att-href="object.get_start_url()" '
                       'style="background-color: #263645; padding: 8px 16px; text-decoration: none; '
                       'color: #ffffff; border-radius: 5px; font-size: 13px;">%s</a></p>') % _("Start Survey"))
        return super().action_invite()

    def _get_answers_values(self):
        """On an anonymous survey Share creates invitations, not answers."""
        values = super()._get_answers_values()
        if self.survey_id.xn_anonymous:
            values['xn_is_invitation'] = True
        return values

    def _send_mail(self, answer):
        mail = super()._send_mail(answer)
        if self.survey_id.xn_hide_sender:
            company = self.env.company
            if not company.email:
                raise UserError(_("Set an email address on the company to send invitations with a hidden sender."))
            mail.sudo().write({
                'author_id': company.partner_id.id,
                'email_from': company.email_formatted,
                'reply_to': company.email_formatted,
            })
        return mail
