# -*- coding: utf-8 -*-
from odoo import models, fields


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    xn_subscription_ops_user_id = fields.Many2one(
        'res.users', string='Operations Manager',
        config_parameter='xn_subscription.ops_user_id',
        domain=[('share', '=', False)])
    xn_subscription_email_from = fields.Char(
        string='Reminder Sender', config_parameter='xn_subscription.email_from')
