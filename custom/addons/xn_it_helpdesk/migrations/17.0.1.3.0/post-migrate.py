# -*- coding: utf-8 -*-
"""17.0.1.3.0: approvers and the IT person who asked follow the ticket.

New approval requests subscribe both (helpdesk.ticket._xn_request_approval).
Open tickets that already had a request get the same followers here, so
messages on them reach the approver and IT too. Following sends no email.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    approvals = env['xn.helpdesk.approval'].search([
        ('state', '!=', 'cancelled'),
        ('ticket_id.stage_id.xn_state', 'not in', ('resolved', 'closed')),
    ])
    tickets = approvals.ticket_id
    for ticket in tickets:
        rows = approvals.filtered(lambda a: a.ticket_id == ticket)
        partners = (rows.approver_id.partner_id | rows.requested_by_id.partner_id) \
            - ticket.message_partner_ids
        if partners:
            ticket.message_subscribe(partner_ids=partners.ids)
    _logger.info("xn_it_helpdesk: approvers and IT requesters now follow %s open tickets",
                 len(tickets))
