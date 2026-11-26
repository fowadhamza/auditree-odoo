# -*- coding: utf-8 -*-
"""Connection quality per laptop, sign-in and 5-minute slot (agent 1.3+).

The agent sends, per slot: connection type (wired / Wi-Fi / mobile / other /
none), the Windows "metered" flag, Wi-Fi signal bars (0-5), TCP connect time
to our server and to Microsoft 365, whether its report went through, and,
at random times, the download speed of a small file from our own bucket.
No network names, IP addresses or locations are sent.

Rows are keyed by (device, sign-in, slot), not by employee, so linking a
sign-in to an employee later needs no update here: the timelines find a
person's rows through the slots of the day (same device and sign-in). There
is no menu or record rule for this model; reports read it with sudo for
days the user may already read, and HR Managers can list it for support.
"""
from odoo import models, fields, api

CONN_TYPES = [
    ('wired', 'Wired'),
    ('wifi', 'Wi-Fi'),
    ('mobile', 'Mobile Data'),
    ('other', 'Other'),
    ('none', 'No Connection'),
]

QUALITIES = [
    ('excellent', 'Excellent'),
    ('good', 'Good'),
    ('fair', 'Fair'),
    ('slow', 'Slow'),
    ('offline', 'Offline'),
    ('unknown', 'Unknown'),
]
QUALITY_LABELS = dict(QUALITIES)
CONN_LABELS = dict(CONN_TYPES)

# Response time (TCP connect, ms) and download speed (Mbps) per grade; the
# worse of the two decides. Grades: 4 excellent, 3 good, 2 fair, 1 slow.
RTT_LIMITS = [(50, 4), (100, 3), (200, 2)]
MBPS_LIMITS = [(25, 4), (10, 3), (3, 2)]
GRADE_NAMES = {4: 'excellent', 3: 'good', 2: 'fair', 1: 'slow'}
QUALITY_ORDER = {'offline': 0, 'slow': 1, 'fair': 2, 'good': 3,
                 'excellent': 4, 'unknown': 5}


def net_quality(conn_type, rtt_ms, m365_ms, mbps, sends_ok, sends_failed):
    """One grade for a slot from what the agent measured."""
    if conn_type == 'none' or (sends_failed and not sends_ok
                               and rtt_ms is None and m365_ms is None):
        return 'offline'
    grades = []
    rtts = [r for r in (rtt_ms, m365_ms) if r is not None]
    if rtts:
        worst = max(rtts)
        grades.append(next((g for limit, g in RTT_LIMITS if worst < limit), 1))
    if mbps is not None:
        grades.append(next((g for limit, g in MBPS_LIMITS if mbps >= limit),
                           1))
    if not grades:
        return 'unknown'
    return GRADE_NAMES[min(grades)]


def _median(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2.0


def _low_percentile(values, pct=10):
    """Nearest-rank low percentile (the slowest 10%), None under 3 values."""
    values = sorted(v for v in values if v is not None)
    if len(values) < 3:
        return None
    return values[max(0, int(len(values) * pct / 100.0 + 0.5) - 1)]


def _grade_rtt(ms):
    return next((g for limit, g in RTT_LIMITS if ms < limit), 1)


def _grade_mbps(mbps):
    return next((g for limit, g in MBPS_LIMITS if mbps >= limit), 1)


def _worst_rtt(r):
    vals = [v for v in (r.get('rtt_ms'), r.get('m365_ms')) if v is not None]
    return max(vals) if vals else None


DIAGNOSES = {
    'wifi': 'Likely weak Wi-Fi or the router',
    'line': 'Likely the internet line',
    'server': 'Our server was slow (Microsoft 365 was fine)',
    'm365': 'Microsoft 365 was slow (our server was fine)',
    'none': 'No connection',
}


def net_diagnosis(rows):
    """Where poor slots were most likely caused, from the router ping
    (agent 1.4+), Wi-Fi bars and the two response times. Returns a key of
    DIAGNOSES or None when nothing was poor or nothing can be said."""
    votes = {}
    for r in rows:
        if r.get('quality') not in ('slow', 'offline'):
            continue
        if r.get('conn_type') == 'none':
            key = 'none'
        else:
            rtt, m365 = r.get('rtt_ms'), r.get('m365_ms')
            gw, loss = r.get('gw_ms'), r.get('gw_loss')
            if rtt is not None and m365 is not None and rtt >= 200 and m365 < 100:
                key = 'server'
            elif rtt is not None and m365 is not None and m365 >= 200 and rtt < 100:
                key = 'm365'
            elif gw is not None or loss:
                key = 'wifi' if (loss or (gw or 0) >= 30) else 'line'
            elif r.get('conn_type') == 'wifi' and r.get('signal_bars') is not None \
                    and r['signal_bars'] <= 2:
                key = 'wifi'
            else:
                continue
        votes[key] = votes.get(key, 0) + 1
    if not votes:
        return None
    return max(votes, key=lambda k: votes[k])


PROBLEM_MINUTES = 60    # slow + offline minutes that lower a day's grade


def net_day_badge(rows):
    """One grade for a person's day (or a laptop's week): the worse of the
    median speed and the median response time, one step lower after an
    hour or more slow or offline. Plus the figures shown on hover."""
    if not rows:
        return None
    measured = [r for r in rows if (r.get('quality') or 'unknown') != 'unknown']
    offline = sum(1 for r in rows if r.get('quality') == 'offline')
    slow = sum(1 for r in rows if r.get('quality') == 'slow')
    speeds = [r['down_mbps'] for r in rows if r.get('down_mbps')]
    rtts = [_worst_rtt(r) for r in rows]
    med_mbps, med_rtt = _median(speeds), _median(rtts)
    grades = []
    if med_rtt is not None:
        grades.append(_grade_rtt(med_rtt))
    if med_mbps is not None:
        grades.append(_grade_mbps(med_mbps))
    lowered = False
    if offline * 2 > len(rows):
        grade = 'offline'
    elif not grades:
        grade = 'unknown'
    else:
        g = min(grades)
        if (slow + offline) * 5 >= PROBLEM_MINUTES and g > 1:
            g -= 1
            lowered = True
        grade = GRADE_NAMES[g]
    good = sum(1 for r in measured if r['quality'] in ('excellent', 'good'))
    pct_good = round(100.0 * good / len(measured)) if measured else None
    minutes = {}
    for r in rows:
        t = r.get('conn_type') or 'other'
        minutes[t] = minutes.get(t, 0) + 5
    metered = sum(5 for r in rows if r.get('metered'))
    p10 = _low_percentile(speeds)
    diag = net_diagnosis(rows)

    def hm(m):
        return '%d:%02d' % (m // 60, m % 60)
    detail = []
    if med_mbps is not None:
        detail.append('%.0f Mbps' % med_mbps)
    if med_rtt is not None:
        detail.append('%d ms' % med_rtt)
    title = [QUALITY_LABELS[grade] + (' (lowered one step: %s slow or offline)'
                                      % hm((slow + offline) * 5) if lowered else '')]
    if pct_good is not None:
        title.append('%d%% of the time good or better' % pct_good)
    if p10 is not None:
        title.append('slowest 10%% of tests: %.1f Mbps' % p10)
    if slow or offline:
        title.append('slow %s, offline %s' % (hm(slow * 5), hm(offline * 5)))
    title.append(', '.join('%s %s' % (CONN_LABELS.get(t, t), hm(m))
                           for t, m in sorted(minutes.items(), key=lambda kv: -kv[1]))
                 + (' (metered %s)' % hm(metered) if metered else ''))
    if diag:
        title.append(DIAGNOSES[diag])
    return {
        'grade': grade,
        'label': QUALITY_LABELS[grade],
        'detail': ', '.join(detail),
        'title': '. '.join(title) + '.',
        'mbps': med_mbps,
        'rtt': med_rtt,
        'p10_mbps': p10,
        'pct_good': pct_good,
        'slow_min': slow * 5,
        'offline_min': offline * 5,
        'tests': len(speeds),
        'jitter': _median([r.get('jitter_ms') for r in rows]),
        'diagnosis': diag,
        'diagnosis_label': DIAGNOSES.get(diag, ''),
    }


def net_label(conn_type, metered, bars):
    """'Wired', 'Wi-Fi 4/5', 'Wi-Fi 3/5, metered', 'Mobile Data'."""
    if not conn_type:
        return ''
    label = CONN_LABELS.get(conn_type, conn_type)
    if conn_type == 'wifi' and bars is not None and bars >= 0:
        label += ' %s/5' % bars
    if metered and conn_type != 'none':
        label += ', metered'
    return label


class XnActivityNet(models.Model):
    _name = 'xn.activity.net'
    _description = 'Activity Connection Check (5 minutes)'
    _order = 'slot_start desc'
    _rec_name = 'slot_start'

    device_id = fields.Many2one('xn.activity.device', string='Computer',
                                required=True, ondelete='cascade')
    user_key = fields.Char(string='Sign-in', required=True)
    slot_start = fields.Datetime(required=True)
    local_date = fields.Date(required=True)
    local_minute = fields.Integer()
    conn_type = fields.Selection(CONN_TYPES, string='Connection')
    metered = fields.Boolean()
    signal_bars = fields.Integer(string='Wi-Fi Signal (0-5)')
    rtt_ms = fields.Integer(string='Server (ms)',
                            help="TCP connect time to our server (agent 1.4+: "
                                 "the middle of three).")
    jitter_ms = fields.Integer(string='Jitter (ms)',
                               help="Spread of the three connect times (agent 1.4+).")
    gw_ms = fields.Integer(string='Router (ms)',
                           help="Ping to the default gateway (agent 1.4+).")
    gw_loss = fields.Integer(string='Router Pings Lost (of 3)')
    m365_ms = fields.Integer(string='Microsoft 365 (ms)',
                             help="TCP connect time to Microsoft 365.")
    down_mbps = fields.Float(string='Download (Mbps)', digits=(16, 1))
    sends_ok = fields.Integer(string='Reports Sent')
    sends_failed = fields.Integer(string='Reports Failed')
    quality = fields.Selection(QUALITIES, index=True)

    _sql_constraints = [
        ('net_uniq', 'UNIQUE(device_id, user_key, slot_start)',
         'Duplicate connection check.'),
    ]

    def init(self):
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS xn_activity_net_date_idx
                ON xn_activity_net (local_date, user_key)
        """)

    # ------------------------------------------------------------------
    # Reading, for the timelines and the dashboard
    # ------------------------------------------------------------------

    @api.model
    def _xn_rows_for(self, pairs_by_day):
        """{(day_key, date): {(device_id, user_key), ...}} ->
        {(day_key, date): [row dicts]}. Callers pass only days the user may
        read; the rows themselves are read with sudo (no record rules)."""
        out = {k: [] for k in pairs_by_day}
        if not pairs_by_day:
            return out
        dates = {d for _k, d in pairs_by_day}
        keys = {uk for pairs in pairs_by_day.values() for _dev, uk in pairs}
        if not keys:
            return out
        rows = self._xn_fetch(
            "n.local_date = ANY(%s) AND n.user_key = ANY(%s)",
            (list(dates), list(keys)))
        by_date = {}
        for (day_key, date), pairs in pairs_by_day.items():
            by_date.setdefault(date, []).append((day_key, pairs))
        for r in rows:
            pair = (r['device_id'], r['user_key'])
            for day_key, pairs in by_date.get(r['local_date'], []):
                if pair in pairs:
                    out[(day_key, r['local_date'])].append(r)
        return out

    @api.model
    def _xn_fetch(self, where, params):
        """Rows as dicts straight from SQL. Not search_read: the ORM reads an
        empty Integer as 0, and a missing response time or router ping must
        stay missing, not count as 0 ms (excellent). Callers make sure the
        user may see the activity these rows belong to."""
        self.flush_model()
        self.env.cr.execute("""
            SELECT n.id, n.device_id, n.user_key, n.slot_start, n.local_date,
                   n.local_minute, n.conn_type, n.metered, n.signal_bars,
                   n.rtt_ms, n.jitter_ms, n.m365_ms, n.gw_ms, n.gw_loss,
                   n.down_mbps, n.sends_ok, n.sends_failed, n.quality
              FROM xn_activity_net n
             WHERE """ + where, params)
        return self.env.cr.dictfetchall()

    @staticmethod
    def _xn_strip_hourly(rows):
        """One block per hour: the grade most of the hour's checks had (ties
        go to the worse one), so the strip shows when, without the 5-minute
        flicker. [{m, len, q, title}]."""
        hours = {}
        for r in rows:
            q = r['quality'] or 'unknown'
            if q == 'unknown':
                continue
            h = (r['local_minute'] or 0) // 60
            hours.setdefault(h, {})
            hours[h][q] = hours[h].get(q, 0) + 1
        out = []
        for h, counts in sorted(hours.items()):
            q = max(counts, key=lambda k: (counts[k], -QUALITY_ORDER[k]))
            parts = ', '.join('%d %s' % (n, QUALITY_LABELS[k].lower())
                              for k, n in sorted(counts.items(),
                                                 key=lambda kv: QUALITY_ORDER[kv[0]]))
            out.append({'m': h * 60, 'len': 60, 'q': q,
                        'title': '%s (%d checks: %s)' % (
                            QUALITY_LABELS[q], sum(counts.values()), parts)})
        return out

    @staticmethod
    def _xn_strip(rows):
        """5-minute strip for a timeline: [{m, q, title}], the worst grade
        when several laptops reported the same slot."""
        by_minute = {}
        for r in rows:
            m = r['local_minute'] or 0
            cur = by_minute.get(m)
            if cur is None or QUALITY_ORDER[r['quality'] or 'unknown'] < \
                    QUALITY_ORDER[cur['quality'] or 'unknown']:
                by_minute[m] = r
        out = []
        for m, r in sorted(by_minute.items()):
            q = r['quality'] or 'unknown'
            parts = [QUALITY_LABELS[q],
                     net_label(r['conn_type'], r['metered'], r['signal_bars'])]
            if r['rtt_ms'] is not None:
                parts.append('server %s ms' % r['rtt_ms'])
            if r.get('jitter_ms') is not None:
                parts.append('jitter %s ms' % r['jitter_ms'])
            if r['m365_ms'] is not None:
                parts.append('Microsoft 365 %s ms' % r['m365_ms'])
            if r.get('gw_ms') is not None or r.get('gw_loss'):
                parts.append('router %s' % (
                    '%s ms' % r['gw_ms'] if r.get('gw_ms') is not None else 'no reply')
                    + (', %s/3 lost' % r['gw_loss'] if r.get('gw_loss') else ''))
            if r['down_mbps']:
                parts.append('%.1f Mbps' % r['down_mbps'])
            out.append({'m': m, 'q': q,
                        'title': ', '.join(p for p in parts if p)})
        return out

    @staticmethod
    def _xn_summary(rows):
        """'Wired 6:10, Wi-Fi 1:20 (metered 0:40). Slow 0:25, offline 0:10.'"""
        if not rows:
            return ''
        def hm(n):
            minutes = n * 5
            return '%d:%02d' % (minutes // 60, minutes % 60)
        by_type, metered, slow, offline = {}, 0, 0, 0
        for r in rows:
            t = r['conn_type'] or 'other'
            by_type[t] = by_type.get(t, 0) + 1
            if r['metered']:
                metered += 1
            if r['quality'] == 'slow':
                slow += 1
            elif r['quality'] == 'offline':
                offline += 1
        order = ['wired', 'wifi', 'mobile', 'other', 'none']
        text = ', '.join('%s %s' % (CONN_LABELS[t], hm(by_type[t]))
                         for t in order if by_type.get(t))
        if metered:
            text += ' (metered %s)' % hm(metered)
        problems = []
        if slow:
            problems.append('slow %s' % hm(slow))
        if offline:
            problems.append('offline %s' % hm(offline))
        if problems:
            text += '. ' + ', '.join(problems).capitalize()
        speeds = [r['down_mbps'] for r in rows if r['down_mbps']]
        if speeds:
            speeds.sort()
            text += '. Median speed %.1f Mbps' % speeds[len(speeds) // 2]
        return text + '.'
