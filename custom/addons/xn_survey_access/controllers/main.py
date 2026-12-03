# -*- coding: utf-8 -*-
from odoo import fields, http
from odoo.http import request

from odoo.addons.survey.controllers.main import Survey


def _is_respondent_only(user):
    """Internal user without Surveys / User: may only open their own invites."""
    return (not user._is_public()
            and not user.share
            and not user.has_group('survey.group_survey_user'))


class XnSurvey(Survey):

    def _fetch_from_access_token(self, survey_token, answer_token):
        survey_sudo, answer_sudo = super()._fetch_from_access_token(survey_token, answer_token)
        if answer_sudo and answer_sudo._xn_is_nameless():
            answer_sudo = answer_sudo._xn_as_nobody()
        return survey_sudo, answer_sudo

    def _check_validity(self, survey_token, answer_token, ensure_token=True, check_partner=True):
        """Respondents may only open an answer that is theirs and is not a test.

        Stock lets anyone holding a survey link start a 'public' survey, run
        /survey/test/ or print the questionnaire. Portal and public users keep
        stock behaviour; this only narrows internal users without survey rights.

        Anonymous surveys: the answer belongs to nobody, so whoever holds its
        token may go on with it, and employees may use the link of an 'Anyone
        with the link' survey. An invitation never takes answers itself.
        """
        survey_sudo, answer_sudo = self._fetch_from_access_token(survey_token, answer_token)
        if survey_sudo.xn_anonymous and not answer_sudo.test_entry:
            if answer_sudo.xn_is_invitation:
                return 'answer_wrong_user'
            return super()._check_validity(
                survey_token, answer_token, ensure_token=ensure_token, check_partner=False)
        user = request.env.user
        if _is_respondent_only(user):
            if survey_sudo.exists() and (
                    not answer_sudo
                    or answer_sudo.test_entry
                    or answer_sudo.partner_id != user.partner_id):
                # Renders survey.survey_access_error.
                return 'answer_wrong_user'
        return super()._check_validity(
            survey_token, answer_token, ensure_token=ensure_token, check_partner=check_partner)

    def _redirect_with_error(self, access_data, error_key):
        # The answer's token changes on submission, so reloading the page after
        # sending an anonymous survey ends up here.
        if error_key == 'token_wrong' and access_data['survey_sudo'].xn_anonymous:
            return self._xn_render_submitted(access_data['survey_sudo'])
        return super()._redirect_with_error(access_data, error_key)

    @http.route()
    def survey_start(self, survey_token, answer_token=None, email=False, **post):
        """A respondent opening the bare survey link lands on their own invite."""
        user = request.env.user
        survey_sudo, answer_sudo = self._fetch_from_access_token(survey_token, answer_token)
        if not answer_token and not user._is_public() and (
                survey_sudo.xn_anonymous or _is_respondent_only(user)):
            own = request.env['survey.user_input'].sudo().search([
                ('survey_id.access_token', '=', survey_token),
                ('partner_id', '=', user.partner_id.id),
                ('test_entry', '=', False),
            ], order='create_date desc', limit=1)
            if own:
                answer_token, answer_sudo = own.access_token, own
        if survey_sudo.xn_anonymous and answer_sudo.xn_is_invitation:
            return self._xn_start_from_invitation(survey_sudo, answer_sudo)
        return super().survey_start(survey_token, answer_token=answer_token, email=email, **post)

    @http.route()
    def survey_retry(self, survey_token, answer_token, **post):
        """Invitations to an anonymous survey are good for one answer."""
        survey_sudo, answer_sudo = self._fetch_from_access_token(survey_token, answer_token)
        if survey_sudo.xn_anonymous and not answer_sudo.test_entry:
            return request.redirect('/survey/start/%s' % survey_sudo.access_token)
        return super().survey_retry(survey_token, answer_token, **post)

    @http.route()
    def survey_submit(self, survey_token, answer_token, **post):
        # Fetched first: the token changes when this is the last page.
        dummy, answer_sudo = self._fetch_from_access_token(survey_token, answer_token)
        res = super().survey_submit(survey_token, answer_token, **post)
        if answer_sudo and answer_sudo._xn_is_nameless():
            answer_sudo._xn_blur_times()
        return res

    def _xn_render_submitted(self, survey_sudo):
        return request.render('xn_survey_access.survey_anonymous_submitted', {'survey': survey_sudo})

    def _xn_start_from_invitation(self, survey_sudo, invitation):
        """Send the invited person to their nameless answer, creating it on the
        first visit. Applies the checks stock makes on a named answer."""
        user = request.env.user
        access_data = {'survey_sudo': survey_sudo, 'answer_sudo': invitation, 'can_answer': True}
        if user._is_public():
            # People with a login must use it: the link alone (which survey
            # managers can look up) would open what they have filled in so far.
            if survey_sudo.users_login_required or invitation.partner_id.user_ids:
                return self._redirect_with_error(access_data, 'survey_auth')
        elif invitation.partner_id != user.partner_id:
            return self._redirect_with_error(access_data, 'answer_wrong_user')
        if invitation.state == 'done':
            return self._xn_render_submitted(survey_sudo)
        if not survey_sudo.active:
            return self._redirect_with_error(access_data, 'survey_closed')
        if invitation.deadline and invitation.deadline < fields.Datetime.now():
            return self._redirect_with_error(access_data, 'answer_deadline')

        token = invitation._xn_answer_token()
        dummy, answer_sudo = self._fetch_from_access_token(survey_sudo.access_token, token)
        if not answer_sudo:
            survey_sudo._create_answer(access_token=token)
        return request.redirect('/survey/%s/%s' % (survey_sudo.access_token, token))
