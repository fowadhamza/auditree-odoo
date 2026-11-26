# -*- coding: utf-8 -*-
from odoo import models, fields


class HelpdeskAddPeopleWizard(models.TransientModel):
    """Add People: who else should follow the ticket. All checks (who may
    add, internal users only) live on helpdesk.ticket._xn_add_people."""
    _name = 'xn.helpdesk.add.people.wizard'
    _description = 'IT Ticket: Add People'

    ticket_id = fields.Many2one('helpdesk.ticket', string='Ticket', required=True)
    user_ids = fields.Many2many(
        'res.users', string='People',
        domain=[('share', '=', False)],
        help="Internal users. They can open the ticket and get every message "
             "on it from now on.")
    note = fields.Text(string='Message',
                       help="Optional: why you are adding them. Sent with the invitation.")

    def action_confirm(self):
        self.ensure_one()
        self.ticket_id._xn_add_people(self.user_ids, self.note)
        return {'type': 'ir.actions.act_window_close'}


class HelpdeskEditWizard(models.TransientModel):
    """Edit Details: the requester corrects subject, description, category
    or priority. Checks live on helpdesk.ticket._xn_edit_details."""
    _name = 'xn.helpdesk.edit.wizard'
    _description = 'IT Ticket: Edit Details'

    ticket_id = fields.Many2one('helpdesk.ticket', string='Ticket', required=True)
    name = fields.Char(string='Subject', required=True)
    description = fields.Html(string='Description')
    category_id = fields.Many2one('helpdesk.ticket.category', string='Category',
                                  required=True)
    priority = fields.Selection(
        [('0', 'Low'), ('1', 'Medium'), ('2', 'High'), ('3', 'Critical')],
        string='Priority')

    def action_confirm(self):
        self.ensure_one()
        self.ticket_id._xn_edit_details({
            'name': self.name,
            'description': self.description,
            'category_id': self.category_id.id,
            'priority': self.priority,
        })
        return {'type': 'ir.actions.act_window_close'}
