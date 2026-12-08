# -*- coding: utf-8 -*-
import logging

from odoo import _, api, models

_logger = logging.getLogger(__name__)


def _norm(text):
    return ' '.join((text or '').split()).lower()


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    @api.model
    def _xn_existing_for_user(self, user):
        """The employee profile a newly created user belongs to, if any.

        1. an active employee already linked to the user;
        2. an active, unlinked employee whose work email is the user's login
           or email;
        3. the only active, unlinked employee with the same name.
        """
        Employee = self.sudo().with_context(active_test=True)
        linked = Employee.search([('user_id', '=', user.id)], limit=1)
        if linked:
            return linked
        unlinked = [('user_id', '=', False), ('company_id', 'in', user.company_ids.ids)]
        emails = {e.strip() for e in (user.login, user.email) if e and '@' in e}
        for email in emails:
            match = Employee.search(unlinked + [('work_email', '=ilike', email)])
            if len(match) == 1:
                return match
        name = _norm(user.name)
        if name:
            candidates = Employee.search(unlinked + [('name', 'ilike', user.name.split()[0])])
            match = candidates.filtered(lambda e: _norm(e.name) == name)
            if len(match) == 1:
                return match
        return Employee.browse()

    def write(self, vals):
        """Keep HR's work mobile and email when a user is linked.

        Linking a user switches work_contact_id to the user's own partner,
        and mobile_phone / work_email are computed from the work contact, so
        whatever HR typed in goes blank. Put back any value that linking
        emptied (the inverse then stores it on the new contact).
        """
        if 'user_id' not in vals:
            return super().write(vals)
        before = {e.id: (e.mobile_phone, e.work_email) for e in self}
        res = super().write(vals)
        for employee in self:
            mobile, email = before[employee.id]
            restore = {}
            if mobile and not employee.mobile_phone and 'mobile_phone' not in vals:
                restore['mobile_phone'] = mobile
            if email and not employee.work_email and 'work_email' not in vals:
                restore['work_email'] = email
            if restore:
                super(HrEmployee, employee).write(restore)
        return res

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('xn_user_create'):
            return super().create(vals_list)
        reused = self.browse()
        to_create = []
        for vals in vals_list:
            user = self.env['res.users'].sudo().browse(vals.get('user_id') or [])
            employee = self._xn_existing_for_user(user) if user else self.browse()
            if not employee:
                to_create.append(vals)
                continue
            if not employee.user_id:
                employee.write({'user_id': user.id})
                # Fill the work email from the new ID if HR left it empty
                # (Daily Work Metrics matches laptops by work email).
                login_email = user.email or (user.login if '@' in (user.login or '') else '')
                if not employee.work_email and login_email:
                    employee.write({'work_email': login_email})
                employee.message_post(body=_(
                    "Linked to the new user %(login)s (created by %(by)s) instead "
                    "of creating a second employee profile.",
                    login=user.login, by=self.env.user.name))
                _logger.info("xn_employee_user_link: user %s linked to existing "
                             "employee %s", user.id, employee.id)
            reused |= employee.with_env(self.env)
        created = super().create(to_create) if to_create else self.browse()
        return reused | created
