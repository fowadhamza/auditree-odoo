# -*- coding: utf-8 -*-
"""Fill Vendor Name for the records imported on 2026-12-04.

Only empty values are set, and only for names we know. Rent has no entry:
the landlord's name is not on record.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

VENDOR_NAMES = {
    'Microsoft 365 Business Premium': 'Microsoft',
    'Microsoft 365 Copilot Business': 'Microsoft',
    'Sophos': 'Sophos',
    'ManageEngine Endpoint Security (free plan)': 'ManageEngine',
    'Adobe': 'Adobe',
    'Upwork Freelancer Plus': 'Upwork',
    'GitHub Copilot Pro': 'GitHub',
    'Apollo.io': 'Apollo.io',
    'LinkedIn Sales Navigator': 'LinkedIn',
    'Canva': 'Canva',
    'Zoho Books': 'Zoho',
    'DigitalOcean': 'DigitalOcean',
    'Claude - Navneet and Faheem': 'Anthropic (Claude)',
    'Claude - Nishath': 'Anthropic (Claude)',
    'Perplexity': 'Perplexity',
    'Naukri': 'Naukri',
    'Kochi Office Electricity': 'KSEB',
    'Airtel': 'Airtel',
    'BSNL': 'BSNL',
}


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {'tracking_disable': True})
    subs = env['xn.subscription'].with_context(active_test=False).search([
        ('vendor_name', '=', False), ('name', 'in', list(VENDOR_NAMES))])
    for sub in subs:
        sub.vendor_name = VENDOR_NAMES[sub.name]
    _logger.info("xn_subscription: filled Vendor Name on %d records", len(subs))
