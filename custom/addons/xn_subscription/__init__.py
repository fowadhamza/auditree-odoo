# -*- coding: utf-8 -*-
import logging

from . import models
from . import wizard

_logger = logging.getLogger(__name__)

OPS_LOGIN = 'ghazala.nishath@auditree.com'
MANAGER_LOGINS = [OPS_LOGIN, 'ayesha.siddiqua@auditree.com',
                  'fowad.hamza@auditree.com']


def post_init_hook(env):
    """Set the Operations Manager and give the managers their access.

    A missing user is logged and skipped, it does not stop the install.
    """
    group = env.ref('xn_subscription.group_xn_subscription_manager')
    for login in MANAGER_LOGINS:
        user = env['res.users'].search([('login', '=ilike', login)], limit=1)
        if not user:
            _logger.info("xn_subscription: no user %s, access not given", login)
            continue
        user.write({'groups_id': [(4, group.id)]})
        _logger.info("xn_subscription: %s is a Subscriptions manager", login)
        if login == OPS_LOGIN:
            env['ir.config_parameter'].set_param(
                'xn_subscription.ops_user_id', user.id)
