# -*- coding: utf-8 -*-
import logging

from odoo import Command

from . import controllers
from . import models
from . import wizard

_logger = logging.getLogger(__name__)

# HR runs surveys from the shared HR login. These people created surveys from
# their own login and asked for survey rights to stay on the HR one only.
HR_LOGIN = 'hr@auditree.com'
HAND_OVER_TO_HR = ('shaik.danyal@auditree.com',)


def _hand_over_to_hr(env, surveys):
    """Make the HR login Surveys / Administrator (Surveys / User can only edit
    surveys it created itself) and Responsible for the surveys of the people
    in HAND_OVER_TO_HR. Returns those people, who then lose their rights."""
    Users = env['res.users'].with_context(active_test=False)
    hr_user = env['res.users'].search([('login', '=', HR_LOGIN)], limit=1)
    if not hr_user:
        return Users
    env.ref('survey.group_survey_manager').write({'users': [Command.link(hr_user.id)]})
    people = Users.search([('login', 'in', HAND_OVER_TO_HR)])
    surveys.filtered(lambda s: s.user_id in people).write({'user_id': hr_user.id})
    return people


def _groups_implying(env, target, exclude):
    """Groups other than `exclude` that grant `target` through implied_ids."""
    return env['res.groups'].search([]).filtered(
        lambda g: g not in exclude and target in g.trans_implied_ids)


def post_init_hook(env):
    """Take Surveys rights away from people who should only be respondents.

    Kept: settings administrators, the HR login, survey owners (Responsible or creator of
    any survey) and anyone who gets Surveys / User from another group (none
    in stock once this module's security data has cut the Interviewer link,
    but a future module could add one). Everyone else
    loses Surveys / User and Administrator and keeps the Respondent role,
    which every internal user has.
    """
    survey_user = env.ref('survey.group_survey_user')
    survey_manager = env.ref('survey.group_survey_manager')
    survey_groups = survey_user | survey_manager

    # Stock survey puts Surveys / Administrator on the new-user template, so
    # every new user got full survey rights. Stop that.
    template = env.ref('base.default_user', raise_if_not_found=False)
    if template:
        template.write({'groups_id': [Command.unlink(g.id) for g in survey_groups]})

    Users = env['res.users'].with_context(active_test=False)
    surveys = env['survey.survey'].with_context(active_test=False).search([])
    handed_over = _hand_over_to_hr(env, surveys)
    keep = (surveys.mapped('user_id') | surveys.mapped('create_uid')) - handed_over
    keep |= env.ref('base.group_system').with_context(active_test=False).users
    keep |= env.ref('base.user_root') | env.ref('base.user_admin')
    keep |= Users.search([('login', '=', HR_LOGIN)])
    for group in _groups_implying(env, survey_user, survey_groups):
        keep |= group.with_context(active_test=False).users

    holders = Users.search([('groups_id', 'in', survey_groups.ids)])
    to_demote = holders - keep
    if not to_demote:
        return
    _logger.info(
        "xn_survey_access: removing Surveys rights from %d user(s): %s",
        len(to_demote), ', '.join(sorted(to_demote.mapped('login'))))
    unlink = [Command.unlink(u.id) for u in to_demote]
    survey_manager.write({'users': unlink})
    survey_user.write({'users': unlink})
