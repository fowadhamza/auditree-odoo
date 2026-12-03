# -*- coding: utf-8 -*-
from odoo import models, _
from odoo.exceptions import UserError


class SurveyInvite(models.TransientModel):
    _inherit = 'survey.invite'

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
