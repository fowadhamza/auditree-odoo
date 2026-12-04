# -*- coding: utf-8 -*-
{
    "name": "Auditree Subscriptions",
    "summary": "Subscriptions, licences and recurring bills with renewal "
               "reminders, seat counts and recorded payments.",
    "description": """
Replaces the subscription and licence spreadsheets and the renewal reminders
kept by hand in a calendar.

* One record per subscription or recurring bill: vendor, department, the
  person responsible, billing cycle, amount and next renewal date.
* Seats: purchased, assigned and available, and who holds each one.
* Reminders by email and Odoo to-do before each renewal. The Operations
  Manager is included from 7 days before until the renewal is recorded.
* Record Payment stores the actual amount and the invoice, and moves the
  renewal date forward.

No passwords and no card or bank details are stored.
    """,
    "version": "17.0.1.0.0",
    "category": "Accounting/Subscriptions",
    "author": "Auditree",
    "license": "LGPL-3",
    "depends": [
        "hr",
        "mail",
    ],
    "data": [
        "security/xn_subscription_security.xml",
        "security/ir.model.access.csv",
        "data/mail_activity_type_data.xml",
        "data/mail_templates.xml",
        "data/ir_cron_data.xml",
        "wizard/subscription_payment_wizard_views.xml",
        "views/subscription_payment_views.xml",
        "views/subscription_seat_views.xml",
        "views/subscription_views.xml",
        "views/hr_employee_views.xml",
        "views/res_config_settings_views.xml",
        "views/subscription_menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": True,
    "auto_install": False,
}
