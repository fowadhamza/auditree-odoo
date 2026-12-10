# -*- coding: utf-8 -*-
{
    "name": "Auditree Partner Polls",
    "summary": "Partners suggest options, rank them in secret, and the lowest "
               "total wins.",
    "description": """
Polls for the partners only. Everyone adds options, then each partner ranks all
of them: 1 for the favourite, then 2, 3 and so on. The option with the lowest
total wins.

Nobody can see another partner's ranking, during the vote or after it. Totals
and the winner appear once the poll is closed.
    """,
    "version": "17.0.1.0.0",
    "category": "Productivity",
    "author": "Auditree",
    "license": "LGPL-3",
    "depends": ["web", "mail"],
    "data": [
        "security/xn_partner_poll_security.xml",
        "security/ir.model.access.csv",
        "data/mail_templates.xml",
        "views/poll_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "xn_partner_poll/static/src/ballot/*",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": True,
}
