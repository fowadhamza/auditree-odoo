# -*- coding: utf-8 -*-
{
    "name": "Auditree Employee / User Link",
    "summary": "A new user is linked to the person's existing employee profile "
               "instead of getting a second one.",
    "description": """
The vendor module oh_employee_creation_from_user creates a new employee for
every new user, without looking for one that already exists. HR creates the
employee first (for the joining checklist), IT then creates the user ID, and
the person ends up with two employee profiles.

With this module, when a user is created Odoo first looks for the person's
employee profile and links the user to it:

* an employee already linked to that user (IT used "Related User" on the
  employee form) is kept as it is;
* otherwise an active employee with no user whose work email is the user's
  login or email;
* otherwise exactly one active employee with no user and the same name
  (ignoring case and extra spaces).

Only when none is found is a new employee created, as before.

Also:

* Linking a user (here or with "Related User" on the employee form) no
  longer blanks the work mobile and work email HR entered; an empty work
  email is filled from the new login.
* Creating several users at once (e.g. an import) no longer fails with
  "Expected singleton" in the vendor module.
""",
    "version": "17.0.1.0.0",
    "category": "Human Resources",
    "author": "Auditree",
    "license": "LGPL-3",
    "depends": ["hr", "oh_employee_creation_from_user"],
    "data": [],
    "installable": True,
    "application": False,
}
