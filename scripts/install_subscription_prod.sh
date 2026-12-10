#!/usr/bin/env bash
# Install xn_subscription (subscriptions, licences, recurring bills) on the
# production VM. Run ON the VM, as a user with sudo, with a tarball built from
# a commit:
#
#   git -c core.autocrlf=false archive --format=tar <commit>:custom/addons #       xn_subscription | gzip > subscription.tar.gz
#
#   CHECK=yes bash install_subscription_prod.sh <tarball>     # read-only
#   CONFIRM=yes bash install_subscription_prod.sh <tarball>   # no prompt
#
# Stages: pre-checks -> backup -> confirm -> unpack -> stop / install /
# reminders off / start -> verify. Odoo is down only between "stop" and "start"
# (about a minute). Success is judged by the module state in the database,
# never by stdout: prod logs to a file. Files are removed again only when the
# database says the module is NOT installed.
#
# The reminder job is switched OFF before Odoo starts, so nothing is mailed
# while the list is still being corrected. Switch it on in Settings > Technical
# > Scheduled Actions > "Subscriptions: renewal reminders". Its first run mails
# every item already due.

set -uo pipefail

TARBALL="${1:-/tmp/subscription.tar.gz}"
DB="AUDITREE_LIVE_NEW"
ROOT="/opt/odoo17/auditreelive"
ADDONS="$ROOT/custom/addons"
LOG="/var/log/auditreelive/auditreelive-server.log"
CONF="/etc/auditreelive-server.conf"
PY="$ROOT/venv/bin/python"
ODOO_BIN="$ROOT/auditreelive-server/odoo-bin"
BACKUP_SCRIPT="/opt/auditree-backup/auditree_backup.sh"
BACKUP_STATUS="/var/backups/auditree/last_status"
URL="https://odoo.auditree.com/web/login"
M="xn_subscription"
DEPENDS=(hr mail)
TS=$(date -u +%Y%m%d_%H%M%S)

step() { printf '\n=== %s ===\n' "$*"; }
fail() { printf '\nSTOPPED: %s\n' "$*"; exit 1; }
sql()  { sudo -u postgres psql -d "$DB" -tAc "$1"; }

module_state() {
    sql "SELECT COALESCE((SELECT state FROM ir_module_module WHERE name = '$1'), 'absent')"
}

managers() {
    sql "SELECT COALESCE(string_agg(u.login, ', ' ORDER BY u.login), '(none)')
           FROM res_groups_users_rel r
           JOIN res_users u ON u.id = r.uid
           JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = r.gid
          WHERE d.module = '$M' AND d.name = 'group_xn_subscription_manager'"
}

CRON_WHERE="id = (SELECT res_id FROM ir_model_data WHERE module = '$M' AND name = 'ir_cron_xn_subscription_reminders')"

# ---------------------------------------------------------------------------
step "1/6 Pre-checks (read-only)"
[ -f "$TARBALL" ] || fail "tarball $TARBALL not found"
listing=$(tar tzf "$TARBALL") || fail "cannot read $TARBALL"
grep -qx "$M/__manifest__.py" <<< "$listing" || fail "tarball does not contain $M/__manifest__.py"
if grep -q $'\r' <(tar xzOf "$TARBALL" "$M/__manifest__.py"); then
    fail "tarball has CRLF line endings - build it with git -c core.autocrlf=false archive"
fi
sudo test -e "$ADDONS/$M" && fail "$ADDONS/$M already exists - already deployed?"
state=$(module_state "$M") || fail "cannot query the database (psql as postgres)"
[ "$state" = "installed" ] && fail "$M is already installed in $DB"
echo "$M: not on disk, database state '$state'"
for m in "${DEPENDS[@]}"; do
    state=$(module_state "$m")
    [ "$state" = "installed" ] || fail "dependency $m is '$state', not installed"
done
systemctl is-active --quiet odoo || fail "odoo is not running right now - investigate first"
echo "Will become Subscriptions managers (active | login), expect 3:"
sql "SELECT active, login FROM res_users WHERE lower(login) IN
      ('ghazala.nishath@auditree.com', 'ayesha.siddiqua@auditree.com', 'fowad.hamza@auditree.com')"
if [ "${CHECK:-}" = "yes" ]; then
    printf '\nCHECK=yes: nothing was changed.\n'
    exit 0
fi

# ---------------------------------------------------------------------------
step "2/6 Backup (pg_dump + filestore)"
sudo "$BACKUP_SCRIPT" || fail "backup script failed"
status=$(sudo cat "$BACKUP_STATUS")
echo "last_status: $status"
case "$status" in
    OK*) ;;
    *) fail "backup status is not OK" ;;
esac

# ---------------------------------------------------------------------------
step "3/6 Confirm"
echo "Odoo will be stopped for about a minute (users see a 502)."
if [ "${CONFIRM:-}" = "yes" ]; then
    echo "CONFIRM=yes set"
else
    read -r -p "Type yes to continue: " answer
    [ "$answer" = "yes" ] || fail "not confirmed"
fi

# ---------------------------------------------------------------------------
step "4/6 Unpack module"
sudo tar xzf "$TARBALL" -C "$ADDONS" || fail "tar extract failed"
sudo chown -R auditreelive:auditreelive "$ADDONS/$M"
sudo ls -ld "$ADDONS/$M"

# ---------------------------------------------------------------------------
step "5/6 Stop Odoo, install, start Odoo"
MARK=$(sudo wc -l < "$LOG")
sudo systemctl stop odoo
echo "Odoo stopped at $(date -u +%H:%M:%S) UTC. Installing (output goes to $LOG)..."
sudo -u auditreelive "$PY" "$ODOO_BIN" --config="$CONF" -d "$DB" -i "$M" --stop-after-init
rc=$?
state=$(module_state "$M")
echo "install exit code: $rc, $M state: $state"
echo "--- log lines from this run (errors and load result) ---"
sudo tail -n +$((MARK + 1)) "$LOG" | grep -iE "ERROR|CRITICAL|Traceback|Modules loaded|$M" || true
echo "--------------------------------------------------------"

if [ "$state" != "installed" ]; then
    echo "Install did not complete; the database was not changed. Removing the files."
    sudo rm -rf "${ADDONS:?}/$M"
    sudo systemctl start odoo
    sleep 20
    systemctl is-active odoo
    fail "install failed (exit $rc). Odoo is back as it was. Send the log lines above."
fi

echo "Switching the reminder job off: $(sql "UPDATE ir_cron SET active = false WHERE $CRON_WHERE")"
cron=$(sql "SELECT active FROM ir_cron WHERE $CRON_WHERE")
[ "$cron" = "f" ] || echo "WARNING: reminder job active = '$cron', expected f. Switch it off by hand."
sudo systemctl start odoo
echo "Started at $(date -u +%H:%M:%S) UTC. Waiting for Odoo to come up..."
sleep 20

# ---------------------------------------------------------------------------
step "6/6 Verify"
systemctl is-active odoo || fail "odoo did not start - run: sudo journalctl -u odoo -n 80"
code=$(curl -s -o /dev/null -w '%{http_code}' "$URL")
echo "GET $URL -> $code"
[ "$code" = "200" ] || echo "WARNING: expected 200. Retry in a minute; if still not 200, run: sudo journalctl -u odoo -n 80"
echo "Module: $(sql "SELECT name || ' ' || state || ' ' || latest_version FROM ir_module_module WHERE name = '$M'")"
echo "Managers: $(managers)"
echo "Operations Manager: $(sql "SELECT u.login FROM ir_config_parameter p JOIN res_users u ON u.id::text = p.value WHERE p.key = '$M.ops_user_id'")"
echo "Reminder job active (expect f): $(sql "SELECT active FROM ir_cron WHERE $CRON_WHERE")"
[ "$rc" = "0" ] || echo "NOTE: module is installed but the exit code was $rc - send the log lines above."
printf '\nDONE.\n'
