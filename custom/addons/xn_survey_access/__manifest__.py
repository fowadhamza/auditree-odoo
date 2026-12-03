# -*- coding: utf-8 -*-
{
    "name": "Auditree Survey Access",
    "summary": "Employees see only the surveys assigned to them; anonymous surveys.",
    "description": """
Every employee gets a "My Surveys" app listing the surveys they have been
invited to, with a button to fill each one in (or review it once submitted).
They get no access to the survey records themselves: no settings, no
participant lists, no completion statistics, and they cannot open a survey
they were not invited to. Those stay with Surveys / User and Administrator.

Surveys can be made anonymous (Options > Anonymous Answers): answers are
stored without name, email, user or time of day. HR sees who has responded,
not who answered what. Hide Sender sends invitations from the company.

Installing the module also removes Surveys rights from everyone who is not a
settings administrator or a survey owner -- see README.
""",
    "version": "17.0.1.1.0",
    "category": "Marketing/Surveys",
    "author": "Auditree",
    "license": "LGPL-3",
    "depends": ["survey", "hr_recruitment_survey"],
    "data": [
        "security/xn_survey_access_security.xml",
        "security/ir.model.access.csv",
        "views/survey_user_input_views.xml",
        "views/survey_survey_views.xml",
        "views/survey_templates.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
