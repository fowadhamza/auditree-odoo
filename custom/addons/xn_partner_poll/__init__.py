# -*- coding: utf-8 -*-
import logging

from . import models

_logger = logging.getLogger(__name__)

PARTNER_LOGINS = ['sharook.mohamed@auditree.com', 'fowad.hamza@auditree.com',
                  'athif.azad@auditree.com', 'syed.faraz@auditree.com']


def post_init_hook(env):
    """Give the partners access. A missing user is logged and skipped."""
    group = env.ref('xn_partner_poll.group_xn_partner_poll')
    for login in PARTNER_LOGINS:
        user = env['res.users'].search([('login', '=ilike', login)], limit=1)
        if user:
            user.write({'groups_id': [(4, group.id)]})
        _logger.info("xn_partner_poll: %s %s", login,
                     "is a partner" if user else "not found, access not given")
