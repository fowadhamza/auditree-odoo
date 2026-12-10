# -*- coding: utf-8 -*-
import json

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, HttpCase, new_test_user, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install', 'xn_survey_access')
class TestSurveyAccess(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr = new_test_user(
            cls.env, 'xn_hr', groups='base.group_user,survey.group_survey_manager', password='xn_hr_pass')
        cls.ann = new_test_user(cls.env, 'xn_ann', groups='base.group_user', password='xn_ann_pass')
        cls.bob = new_test_user(cls.env, 'xn_bob', groups='base.group_user', password='xn_bob_pass')
        cls.env.company.email = 'office@example.com'

    def _survey(self, **vals):
        return self.env['survey.survey'].with_user(self.hr).create(dict({
            'title': 'Manager feedback',
            'access_mode': 'token',
            'questions_layout': 'page_per_question',
            'question_and_page_ids': [
                (0, 0, {'title': 'Comments', 'question_type': 'char_box', 'sequence': 1}),
                (0, 0, {'title': 'Your email', 'question_type': 'char_box', 'sequence': 2,
                        'save_as_email': True, 'validation_email': True}),
            ],
        }, **vals))

    def _share(self, survey, partners):
        wizard = self.env['survey.invite'].with_user(self.hr).create({
            'survey_id': survey.id,
            'partner_ids': [(6, 0, partners.ids)],
            'template_id': self.env.ref('survey.mail_template_user_input_invite').id,
        })
        last = self.env['mail.mail'].sudo().search([], order='id desc', limit=1).id
        wizard.action_invite()
        return self.env['mail.mail'].sudo().search([('id', '>', last)])

    def _rpc(self, url, **params):
        res = self.url_open(url, data=json.dumps({'params': params}),
                            headers={'Content-Type': 'application/json'})
        return res.json()['result']

    def _tokens(self, response):
        return response.url.split('?')[0].rstrip('/').split('/')[-1]

    def _fill(self, survey, token, texts=('He shouts', 'ann@example.com')):
        base = '%s/%s' % (survey.access_token, token)
        self.assertNotIn('error', self._rpc('/survey/begin/' + base)[1])
        for question, text in zip(survey.question_ids, texts):
            res = self._rpc('/survey/submit/' + base,
                            **{'question_id': question.id, str(question.id): text})
            self.assertNotIn('error', res[1])
        return res

    def _inputs(self, survey):
        self.env.invalidate_all()
        inputs = self.env['survey.user_input'].search([('survey_id', '=', survey.id)])
        return inputs.filtered('xn_is_invitation'), inputs.filtered(lambda i: not i.xn_is_invitation)

    # ------------------------------------------------------------

    def test_anonymous_invited(self):
        survey = self._survey(xn_anonymous=True, xn_hide_sender=True)
        mails = self._share(survey, self.ann.partner_id | self.bob.partner_id)
        self.assertEqual(len(mails), 2)
        for mail in mails:
            self.assertIn('office@example.com', mail.email_from)
            self.assertIn('office@example.com', mail.reply_to)
            self.assertNotIn(self.hr.partner_id, mail.author_id)
            self.assertNotIn(self.hr.name, mail.body_html)
        invitations, answers = self._inputs(survey)
        self.assertEqual(invitations.partner_id, self.ann.partner_id | self.bob.partner_id)
        self.assertFalse(answers)
        self.assertNotIn(self.hr, invitations.create_uid | invitations.write_uid)
        self.assertFalse(invitations.user_input_line_ids)
        mine = invitations.filtered(lambda i: i.partner_id == self.ann.partner_id)
        stamp = mine.write_date
        start = '/survey/start/%s?answer_token=%s' % (survey.access_token, mine.access_token)

        # Somebody holding only the link (HR can look it up) gets nowhere.
        self.authenticate(None, None)
        self.assertIn('/web/login', self.url_open(start).text)
        self.authenticate('xn_hr', 'xn_hr_pass')
        self.assertIn('Survey Access Error', self.url_open(start).text)
        self.assertFalse(self._inputs(survey)[1])

        self.authenticate('xn_ann', 'xn_ann_pass')
        # The invitation itself never takes answers.
        refused = self._rpc('/survey/begin/%s/%s' % (survey.access_token, mine.access_token))
        self.assertEqual(refused[1]['error'], 'answer_wrong_user')
        page = self.url_open(start)
        self.assertIn('This survey is anonymous', page.text)
        token = self._tokens(page)
        self.assertNotEqual(token, mine.access_token)
        # Leaving and coming back, also by the bare link, resumes the same answer.
        self.assertEqual(self._tokens(self.url_open(start)), token)
        self.assertEqual(self._tokens(self.url_open('/survey/start/%s' % survey.access_token)), token)
        done = self._fill(survey, token)
        self.assertIn('Thank you', done[1]['survey_content'])
        self.assertNotIn('Take Again', done[1]['survey_content'])

        invitations, answer = self._inputs(survey)
        self.assertEqual(len(answer), 1)
        self.assertEqual(answer.state, 'done')
        self.assertEqual(mine.state, 'done')
        self.assertEqual((invitations - mine).state, 'new')
        self.assertIn('He shouts', answer.user_input_line_ids.mapped('value_char_box'))
        # Nothing on the answer identifies anybody.
        self.assertFalse(answer.partner_id or answer.email or answer.nickname or answer.invite_token)
        root = self.env.ref('base.user_root')
        lines = answer.user_input_line_ids
        self.assertEqual(answer.create_uid | answer.write_uid | lines.create_uid | lines.write_uid, root)
        self.assertFalse(answer.message_ids or answer.message_follower_ids)
        times = [answer.create_date, answer.write_date, answer.start_datetime, answer.end_datetime]
        times += lines.mapped('create_date') + lines.mapped('write_date')
        for moment in times:
            self.assertEqual((moment.hour, moment.minute, moment.second, moment.microsecond), (0, 0, 0, 0))
        # Nor does the invitation say when it was answered, and the link
        # between the two can no longer be recomputed.
        self.assertEqual(mine.write_date, stamp)
        self.assertFalse(mine.start_datetime or mine.end_datetime)
        self.assertNotIn(answer.access_token, [token, mine._xn_answer_token()])

        # One answer per invitation.
        self.assertIn('already been used', self.url_open(start).text)
        self.assertIn('already been used', self.url_open('/survey/%s/%s' % (survey.access_token, token)).text)
        self.url_open('/survey/retry/%s/%s' % (survey.access_token, answer.access_token))
        self.assertEqual(self._inputs(survey)[1], answer)

        as_hr = survey.with_user(self.hr)
        as_hr.invalidate_recordset()
        self.assertEqual((as_hr.answer_count, as_hr.answer_done_count), (2, 1))
        Input = self.env['survey.user_input'].with_user(self.hr)
        self.assertEqual(Input.search(as_hr.action_survey_user_input()['domain'] + [('survey_id', '=', survey.id)]), invitations)
        self.authenticate('xn_hr', 'xn_hr_pass')
        results = self.url_open('/survey/results/%s' % survey.id)
        self.assertEqual(results.status_code, 200)
        self.assertIn('He shouts', results.text)
        self.assertNotIn(self.ann.name, results.text)

    def test_anonymous_my_surveys(self):
        survey = self._survey(xn_anonymous=True)
        self._share(survey, self.ann.partner_id)
        Input = self.env['survey.user_input']
        mine = Input.with_user(self.ann).search([])
        self.assertEqual(mine.xn_survey_title, 'Manager feedback')
        self.assertTrue(mine.xn_anonymous)
        self.assertIn('/survey/start/', mine.action_xn_open_survey()['url'])
        self.authenticate('xn_ann', 'xn_ann_pass')
        self._fill(survey, self._tokens(self.url_open(mine.action_xn_open_survey()['url'])))
        self.env.invalidate_all()
        self.assertEqual(Input.with_user(self.ann).search([]), mine)
        self.assertEqual(mine.state, 'done')
        self.assertIn('/survey/start/', mine.action_xn_open_survey()['url'])
        self.assertFalse(Input.with_user(self.bob).search([]))

    def test_anonymous_public_link(self):
        survey = self._survey(xn_anonymous=True, access_mode='public')
        for login in ('xn_bob', None):
            self.authenticate(login, login and 'xn_bob_pass')
            token = self._tokens(self.url_open('/survey/start/%s' % survey.access_token))
            self._fill(survey, token)
        invitations, answers = self._inputs(survey)
        self.assertFalse(invitations)
        self.assertEqual(answers.mapped('state'), ['done', 'done'])
        self.assertFalse(answers.partner_id or any(answers.mapped('email')) or any(answers.mapped('nickname')))
        self.assertEqual(answers.create_uid | answers.write_uid, self.env.ref('base.user_root'))

    def test_anonymous_deadline_and_closed(self):
        survey = self._survey(xn_anonymous=True)
        self._share(survey, self.ann.partner_id)
        invitation = self._inputs(survey)[0]
        self.authenticate('xn_ann', 'xn_ann_pass')
        invitation.deadline = fields.Datetime.subtract(fields.Datetime.now(), days=1)
        self.assertIn('expired', self.url_open('/survey/start/%s' % survey.access_token).text)
        invitation.deadline = False
        survey.action_archive()
        self.assertIn('expired', self.url_open('/survey/start/%s' % survey.access_token).text)
        self.assertFalse(self._inputs(survey)[1])

    def test_anonymous_locked(self):
        survey = self._survey(xn_anonymous=True)
        survey.xn_anonymous = False
        survey.xn_anonymous = True
        with self.assertRaises(ValidationError):
            survey.survey_type = 'live_session'
        self._share(survey, self.ann.partner_id)
        with self.assertRaises(UserError):
            survey.xn_anonymous = False
        self.assertTrue(survey.copy().xn_anonymous)

    def test_named_survey_unchanged(self):
        survey = self._survey()
        mails = self._share(survey, self.ann.partner_id)
        self.assertEqual(mails.author_id, self.hr.partner_id)
        answer = self._inputs(survey)[1]
        self.assertEqual(answer.partner_id, self.ann.partner_id)
        self.authenticate('xn_ann', 'xn_ann_pass')
        token = self._tokens(self.url_open('/survey/start/%s' % survey.access_token))
        self.assertEqual(token, answer.access_token)
        self._fill(survey, token)
        self.assertEqual(self._inputs(survey)[1], answer)
        self.assertEqual((answer.state, answer.email), ('done', 'ann@example.com'))

    def test_invitation_message(self):
        survey = self._survey()
        context = survey.with_user(self.hr).action_send_survey()['context']
        Wizard = self.env['survey.invite'].with_user(self.hr).with_context(context)
        form = Form(Wizard)
        self.assertEqual(form.subject, 'Please fill in our survey')
        form.partner_ids.add(self.ann.partner_id)
        wizard = form.save()
        last = self.env['mail.mail'].sudo().search([], order='id desc', limit=1).id
        wizard.action_invite()
        mail = self.env['mail.mail'].sudo().search([('id', '>', last)])
        token = self._inputs(survey)[1].access_token
        self.assertEqual(mail.body_html.count(token), 1)
        self.assertIn(self.ann.name, mail.body_html)
        self.assertIn('Manager feedback', mail.body_html)
        for unwanted in ('ertification', 'respond by', '[Name]', '[Survey title]'):
            self.assertNotIn(unwanted, mail.body_html)

        # HR's own text without the button, and a deadline in the standard one.
        form = Form(Wizard)
        form.partner_ids.add(self.bob.partner_id)
        form.body = '<p>Our own words</p>'
        form.save().action_invite()
        mail = self.env['mail.mail'].sudo().search([('id', '>', mail.id)])
        self.assertIn('Our own words', mail.body_html)
        self.assertIn('Start Survey', mail.body_html)
        answer = self._inputs(survey)[1].filtered(lambda i: i.partner_id == self.bob.partner_id)
        self.assertIn(answer.access_token, mail.body_html)

        form = Form(Wizard)
        form.partner_ids.add(self.hr.partner_id)
        form.deadline = '2030-05-17 10:00:00'
        form.save().action_invite()
        mail = self.env['mail.mail'].sudo().search([('id', '>', mail.id)])
        self.assertIn('respond by', mail.body_html)
        self.assertIn('2030', mail.body_html)

    @mute_logger('odoo.addons.base.models.ir_model', 'odoo.addons.base.models.ir_rule')
    def test_respondent_restricted(self):
        survey = self._survey(access_mode='public')
        self._share(survey, self.ann.partner_id)
        with self.assertRaises(AccessError):
            survey.with_user(self.bob).read(['title'])
        with self.assertRaises(AccessError):
            self.env['survey.user_input.line'].with_user(self.bob).search([])
        self.authenticate('xn_bob', 'xn_bob_pass')
        self.assertIn('Survey Access Error', self.url_open('/survey/start/%s' % survey.access_token).text)
        self.assertEqual(len(self._inputs(survey)[1]), 1)
