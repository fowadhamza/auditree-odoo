# -*- coding: utf-8 -*-
from odoo import api, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model_create_multi
    def create(self, vals_list):
        """Mark employee creation that happens inside user creation.

        Both core hr (create_employee) and oh_employee_creation_from_user
        create employees from here; hr.employee.create reuses the person's
        existing profile when it sees this flag (models/hr_employee.py).

        Users are created one at a time: the vendor's create reads
        result['name'] and so fails with "Expected singleton" on any batch
        (e.g. a user import).
        """
        flagged = super(ResUsers, self.with_context(xn_user_create=True))
        users = self.browse()
        for vals in vals_list:
            users |= flagged.create([vals])
        # Do not let the flag travel with the returned records.
        return users.with_env(self.env)
