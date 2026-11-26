# -*- coding: utf-8 -*-
"""Connection alerts (module 17.0.1.9.0, agent 1.3+ data).

1. Devices get a 7-day connection badge and figures (computed on read).
2. Daily, weekdays: a laptop whose last two working days with data were
   both poor is emailed to IT once, until a good day clears it.
3. Every 10 minutes: when half or more of the laptops that reported in the
   last 40 minutes were mostly slow or offline, a company-wide incident is
   opened (and emailed), and closed (and emailed) once it has been clear
   for 30 minutes. The response times split it into Microsoft 365, our
   server, or the internet in general.

A laptop that is fully offline cannot report until it reconnects; its
queued checks then arrive and are judged on their own times, so a total
outage is recorded when connections come back, not while it lasts.

Both alerts go to Laptop Alerts To (else the digest recipients) and are
switched off by Agent Setup > Connection Alerts.
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import models, fields, api, _

from .activity_net import net_day_badge, QUALITIES, _median, _worst_rtt
from .activity_settings import get_settings

_logger = logging.getLogger(__name__)

# A poor day (daily alert)
POOR_DAY_MINUTES = 60      # slow + offline
POOR_DAY_MBPS = 5.0        # median speed under this ...
POOR_DAY_MIN_TESTS = 4     # ... from at least this many speed tests
POOR_DAY_RTT = 200         # median response time over this (ms)
# A company-wide incident
INCIDENT_WINDOW = timedelta(minutes=40)
INCIDENT_LAG = timedelta(minutes=5)       # newest slots are still arriving
INCIDENT_MIN_DEVICES = 4
INCIDENT_SHARE = 0.5
INCIDENT_CLEAR = timedelta(minutes=30)

TD = 'padding:4px 8px;vertical-align:top'
TH = 'text-align:left;padding:4px 8px'


def poor_day(badge):
    """True when a day's badge (net_day_badge) counts as a poor day."""
    if not badge:
        return False
    if badge['slow_min'] + badge['offline_min'] >= POOR_DAY_MINUTES:
        return True
    if badge['tests'] >= POOR_DAY_MIN_TESTS and badge['mbps'] is not None \
            and badge['mbps'] < POOR_DAY_MBPS:
        return True
    return badge['rtt'] is not None and badge['rtt'] > POOR_DAY_RTT


def _day_text(date, badge):
    parts = [date.strftime('%a %d %b'), badge['label']]
    if badge['detail']:
        parts.append(badge['detail'])
    if badge['slow_min'] or badge['offline_min']:
        parts.append('slow %d min, offline %d min' % (badge['slow_min'], badge['offline_min']))
    return ' - '.join(parts)


class XnActivityDeviceNet(models.Model):
    _inherit = 'xn.activity.device'

    update_checked_at = fields.Datetime(
        string='Update Checked', readonly=True,
        help="When the laptop's updater (agent 1.4+) last asked for a new version.")
    net_alerted_on = fields.Date(
        string='Connection Alert Sent', readonly=True,
        help="Day of the last 'poor connection' alert. Cleared by a good day, "
             "so each problem is reported once.")
    net_week_quality = fields.Selection(
        QUALITIES, string='Connection (7 days)', compute='_compute_net_week',
        help="The worse of the 7-day median speed and median response time, "
             "one step lower after an hour or more slow or offline.")
    net_week_mbps = fields.Float(string='Median Speed (7 days)', digits=(16, 1),
                                 compute='_compute_net_week')
    net_week_rtt = fields.Integer(string='Median Response (7 days, ms)',
                                  compute='_compute_net_week')
    net_week_pct_good = fields.Integer(string='Good or Better (7 days, %)',
                                       compute='_compute_net_week')
    net_week_diagnosis = fields.Char(string='Likely Cause (7 days)',
                                     compute='_compute_net_week')

    def _compute_net_week(self):
        rows_by_dev = {}
        if self.ids:
            since = fields.Datetime.now() - timedelta(days=7)
            for r in self.env['xn.activity.net']._xn_fetch(
                    "n.device_id = ANY(%s) AND n.slot_start >= %s",
                    (list(self.ids), since)):
                rows_by_dev.setdefault(r['device_id'], []).append(r)
        for dev in self:
            badge = net_day_badge(rows_by_dev.get(dev.id, []))
            dev.net_week_quality = badge['grade'] if badge else False
            dev.net_week_mbps = badge['mbps'] or 0.0 if badge else 0.0
            dev.net_week_rtt = int(badge['rtt']) if badge and badge['rtt'] is not None else 0
            dev.net_week_pct_good = badge['pct_good'] or 0 if badge else 0
            dev.net_week_diagnosis = badge['diagnosis_label'] if badge else False

    # ------------------------------------------------------------------
    # Daily: laptops with a poor connection two working days running
    # ------------------------------------------------------------------

    @api.model
    def _cron_net_alert(self):
        now = fields.Datetime.now()
        if now.weekday() >= 5 or not get_settings(self.env)['net_alerts']:
            return
        today = fields.Date.context_today(self)
        rows = self.env['xn.activity.net']._xn_fetch(
            "n.local_date >= %s AND n.local_date < %s",
            (today - timedelta(days=14), today))
        by_dev = {}
        for r in rows:
            if r['local_date'].weekday() < 5:
                by_dev.setdefault(r['device_id'], {}).setdefault(
                    r['local_date'], []).append(r)
        devices = self.sudo().with_context(active_test=False).browse(list(by_dev))
        alert, clear = [], self.browse()
        for dev in devices:
            days = sorted(by_dev[dev.id].items())[-2:]
            badges = [(d, net_day_badge(rs)) for d, rs in days]
            if badges and not poor_day(badges[-1][1]):
                if dev.net_alerted_on:
                    clear |= dev
                continue
            if len(badges) == 2 and all(poor_day(b) for _d, b in badges) \
                    and not dev.net_alerted_on and dev.active:
                diag = net_day_badge([r for _d, rs in days for r in rs])['diagnosis_label']
                alert.append((dev, badges, diag))
        if clear:
            clear.write({'net_alerted_on': False})
        if not alert:
            return
        to = self._xn_alert_recipients()
        if not to:
            _logger.info("xn_activity: %d laptops with a poor connection, no "
                         "alert recipients", len(alert))
            return
        body_rows = Markup('').join(
            Markup('<tr><td style="%s">%s</td><td style="%s">%s</td>'
                   '<td style="%s">%s</td><td style="%s">%s</td></tr>') % (
                TD, dev.name, TD, dev.employee_id.name or dev.last_user_key or '-',
                TD, Markup('<br/>').join(_day_text(d, b) for d, b in badges),
                TD, diag or '-')
            for dev, badges, diag in alert)
        body = Markup(
            '<p>These laptops had a poor connection on their last two working '
            'days (an hour or more slow or offline, a median speed under %s '
            'Mbps, or a median response time over %s ms).</p>'
            '<table style="border-collapse:collapse;font-size:13px">'
            '<tr><th style="%s">Computer</th><th style="%s">Person</th>'
            '<th style="%s">Days</th><th style="%s">Likely cause</th></tr>%s</table>'
            '<p style="color:#888">Weak Wi-Fi or the router: a cable or moving '
            'closer usually helps. The internet line: the provider or the '
            'office line. You get this once per laptop until it has a good '
            'day. Details: Employees &gt; Activity &gt; Devices.</p>'
        ) % (int(POOR_DAY_MBPS), POOR_DAY_RTT, TH, TH, TH, TH, body_rows)
        self.env['mail.mail'].sudo().create({
            'subject': _('Activity: %d laptop(s) with a poor connection', len(alert)),
            'email_to': ','.join(to),
            'body_html': body,
            'auto_delete': True,
        })
        self.browse([dev.id for dev, _b, _d in alert]).write({'net_alerted_on': today})
        _logger.info("xn_activity: poor connection alert for %s",
                     ', '.join(dev.name for dev, _b, _d in alert))


class XnActivityNetIncident(models.Model):
    _name = 'xn.activity.net.incident'
    _description = 'Company-wide Connection Incident'
    _order = 'start_at desc'
    _rec_name = 'start_at'

    kind = fields.Selection([
        ('internet', 'Internet slow or down'),
        ('m365', 'Microsoft 365 slow'),
        ('server', 'Our server (Odoo) slow'),
    ], string='What', required=True, readonly=True)
    start_at = fields.Datetime(string='Started', required=True, readonly=True)
    last_poor_at = fields.Datetime(string='Last Seen Poor', readonly=True)
    end_at = fields.Datetime(string='Ended', readonly=True)
    devices_affected = fields.Integer(string='Laptops Affected', readonly=True)
    devices_total = fields.Integer(string='Laptops Reporting', readonly=True)
    detail = fields.Text(readonly=True)
    duration_minutes = fields.Integer(string='Minutes', compute='_compute_duration')

    @api.depends('start_at', 'end_at', 'last_poor_at')
    def _compute_duration(self):
        for inc in self:
            end = inc.end_at or inc.last_poor_at or inc.start_at
            inc.duration_minutes = int((end - inc.start_at).total_seconds() // 60) \
                if end and inc.start_at else 0

    @api.model
    def _xn_assess(self, now):
        """(kind, affected, total, first poor slot, last poor slot, detail)
        for the window, or None when it is not a company-wide problem."""
        rows = self.env['xn.activity.net']._xn_fetch(
            "n.slot_start >= %s AND n.slot_start < %s",
            (now - INCIDENT_WINDOW, now - INCIDENT_LAG))
        by_dev = {}
        for r in rows:
            by_dev.setdefault(r['device_id'], []).append(r)
        total = len(by_dev)
        poor = {}
        for dev_id, rs in by_dev.items():
            bad = [r for r in rs if r['quality'] in ('slow', 'offline')]
            if len(bad) * 2 >= len(rs):
                poor[dev_id] = bad
        if total < INCIDENT_MIN_DEVICES or len(poor) < total * INCIDENT_SHARE:
            return None
        server_only = m365_only = 0
        for bad in poor.values():
            rtt = _median([r['rtt_ms'] for r in bad])
            m365 = _median([r['m365_ms'] for r in bad])
            if rtt is not None and m365 is not None:
                if rtt >= 200 and m365 < 100:
                    server_only += 1
                elif m365 >= 200 and rtt < 100:
                    m365_only += 1
        if server_only * 2 > len(poor):
            kind = 'server'
        elif m365_only * 2 > len(poor):
            kind = 'm365'
        else:
            kind = 'internet'
        all_bad = [r for bad in poor.values() for r in bad]
        first = min(r['slot_start'] for r in all_bad)
        last = max(r['slot_start'] for r in all_bad) + timedelta(minutes=5)
        worst = _median([_worst_rtt(r) for r in all_bad])
        offline = sum(1 for r in all_bad if r['quality'] == 'offline')
        detail = '%d of %d laptops mostly slow or offline; median response %s; %d offline checks.' % (
            len(poor), total, '%d ms' % worst if worst is not None else 'n/a', offline)
        return kind, len(poor), total, first, last, detail

    @api.model
    def _cron_net_incident(self):
        if not get_settings(self.env)['net_alerts']:
            return
        now = fields.Datetime.now()
        found = self._xn_assess(now)
        current = self.sudo().search([('end_at', '=', False)], limit=1)
        Device = self.env['xn.activity.device']
        to = Device._xn_alert_recipients()
        if found:
            kind, affected, total, first, last, detail = found
            if current:
                current.write({
                    'last_poor_at': max(current.last_poor_at or last, last),
                    'devices_affected': max(current.devices_affected, affected),
                    'devices_total': max(current.devices_total, total),
                    'detail': detail,
                })
                return
            inc = self.sudo().create({
                'kind': kind, 'start_at': first, 'last_poor_at': last,
                'devices_affected': affected, 'devices_total': total,
                'detail': detail,
            })
            inc._xn_mail(to, opened=True)
            _logger.info("xn_activity: connection incident %s opened: %s", kind, detail)
        elif current and (not current.last_poor_at
                          or now - current.last_poor_at >= INCIDENT_CLEAR):
            current.write({'end_at': current.last_poor_at or now})
            current._xn_mail(to, opened=False)
            _logger.info("xn_activity: connection incident %s closed", current.kind)

    def _xn_mail(self, to, opened):
        self.ensure_one()
        if not to:
            return
        what = dict(self._fields['kind']._description_selection(self.env))[self.kind]
        advice = {
            'internet': 'Check the office internet line and router; if people '
                        'are working from different places, it may be the provider.',
            'm365': 'Outlook and Teams are affected; check the Microsoft 365 '
                    'service health page. Odoo is fine.',
            'server': 'Odoo is slow for everyone while Microsoft 365 is fine: '
                      'check the Odoo server.',
        }[self.kind]
        if opened:
            subject = _('Connection problem: %s (%s of %s laptops)',
                        what, self.devices_affected, self.devices_total)
            body = Markup('<p><b>%s</b> since %s UTC.</p><p>%s</p><p>%s</p>'
                          '<p style="color:#888">You get one more email when it has '
                          'been clear for 30 minutes. History: Employees &gt; '
                          'Activity &gt; Connection Incidents.</p>') % (
                what, fields.Datetime.to_string(self.start_at), self.detail, advice)
        else:
            subject = _('Connection back to normal: %s (%s min)', what, self.duration_minutes)
            body = Markup('<p><b>%s</b> from %s to %s UTC (%s minutes), at most '
                          '%s of %s laptops affected.</p>') % (
                what, fields.Datetime.to_string(self.start_at),
                fields.Datetime.to_string(self.end_at), self.duration_minutes,
                self.devices_affected, self.devices_total)
        self.env['mail.mail'].sudo().create({
            'subject': subject,
            'email_to': ','.join(to),
            'body_html': body,
            'auto_delete': True,
        })
