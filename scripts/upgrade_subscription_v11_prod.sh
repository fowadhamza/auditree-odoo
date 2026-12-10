#!/usr/bin/env bash
# Upgrade xn_subscription on the production VM from 17.0.1.0.0 to 17.0.1.1.0
# (Vendor Name field; Vendor renamed Billing Company and limited to companies,
# so employees no longer fill the list). Run ON the VM, as a user with sudo,
# after copying the tarball and the base fingerprint (both built from commits,
# not the working tree):
#
#   git -c core.autocrlf=false archive --format=tar <commit>:custom/addons #       xn_subscription | gzip > /tmp/subscription_v11.tar.gz
#   (base fingerprint: the xn_subscription tree of prod-2026-12-08b)
#   bash /tmp/upgrade_subscription_v11_prod.sh
#
# Stages: pre-checks (incl. drift check) -> backup -> confirm -> swap code ->
# stop / -u / start -> verify. It stops at the first problem. Odoo is down
# only between "stop" and "start" (about a minute). CONFIRM=yes skips the
# prompt.
#
# The migration fills Vendor Name for the records imported on 2026-12-04
# (empty values only). Upgrading sends no email. The reminder job stays OFF:
# its record is noupdate, and the script switches it off again before Odoo
# starts in case anything turned it on.
#
# Success is judged by exit code + latest_version in the database, never by
# stdout (prod logs to a file; CLAUDE.md s8). If the -u fails, Odoo rolls
# the database back, so the old code is put back too.

set -uo pipefail

TARBALL="${1:-/tmp/subscription_v11.tar.gz}"
BASE_SHA="${2:-/tmp/subscription_v11_base.sha}"
DB="AUDITREE_LIVE_NEW"
MODULE="xn_subscription"
NEW_VERSION="17.0.1.1.0"
ADDONS="/opt/odoo17/auditreelive/custom/addons"
# Outside custom/addons: Odoo scans that directory for modules.
OLD_COPY="/opt/odoo17/auditreelive/rollback/${MODULE}_$(date -u +%Y%m%d_%H%M%S)"
LOG="/var/log/auditreelive/auditreelive-server.log"
CONF="/etc/auditreelive-server.conf"
PY="/opt/odoo17/auditreelive/venv/bin/python"
ODOO_BIN="/opt/odoo17/auditreelive/auditreelive-server/odoo-bin"
BACKUP_SCRIPT="/opt/auditree-backup/auditree_backup.sh"
BACKUP_STATUS="/var/backups/auditree/last_status"
URL="https://odoo.auditree.com/web/login"

CRON_WHERE="id = (SELECT res_id FROM ir_model_data WHERE module = 'xn_subscription' AND name = 'ir_cron_xn_subscription_reminders')"

step() { printf '\n=== %s ===\n' "$*"; }
fail() { printf '\nSTOPPED: %s\n' "$*"; exit 1; }
sql()  { sudo -u postgres psql -d "$DB" -tAc "$1"; }
fingerprint() {
    # One line per file: sha256 of the content with CRs stripped, then path.
    # All of it as root: the addons tree is not readable by login users, so
    # even the cd must be inside sudo. Fails loudly if the directory is
    # unreadable instead of printing an empty list.
    sudo bash -c '
        set -o pipefail
        cd "$1" || exit 1
        find . -type f ! -path "*/__pycache__/*" ! -name "*.pyc" -print0 \
            | LC_ALL=C sort -z \
            | while IFS= read -r -d "" f; do
                  printf "%s  %s\n" "$(tr -d "\r" < "$f" | sha256sum | cut -c1-64)" "$f"
              done' _ "$1"
}

# ---------------------------------------------------------------------------
step "1/6 Pre-checks (read-only)"
[ -f "$TARBALL" ] || fail "tarball $TARBALL not found"
[ -f "$BASE_SHA" ] || fail "base fingerprint $BASE_SHA not found"
listing=$(tar tzf "$TARBALL") || fail "cannot read $TARBALL"
grep -qx "$MODULE/__manifest__.py" <<< "$listing" || fail "tarball does not contain $MODULE/__manifest__.py"
if grep -q $'\r' <(tar xzOf "$TARBALL" "$MODULE/__manifest__.py"); then
    fail "tarball has CRLF line endings - build it with git -c core.autocrlf=false archive"
fi
grep -q "\"$NEW_VERSION\"" <(tar xzOf "$TARBALL" "$MODULE/__manifest__.py") \
    || fail "tarball manifest is not version $NEW_VERSION"
sudo test -d "$ADDONS/$MODULE" || fail "$ADDONS/$MODULE not found on disk"
state=$(sql "SELECT state FROM ir_module_module WHERE name = '$MODULE'") \
    || fail "cannot query the database (psql as postgres)"
version=$(sql "SELECT latest_version FROM ir_module_module WHERE name = '$MODULE'")
echo "$MODULE: state '$state', version '$version'"
[ "$state" = "installed" ] || fail "$MODULE is '$state', expected installed"
[ "$version" = "17.0.1.0.0" ] || fail "$MODULE is at '$version', expected 17.0.1.0.0"

echo "Drift check against the base commit..."
prod_fp=$(fingerprint "$ADDONS/$MODULE") || fail "could not fingerprint $ADDONS/$MODULE"
[ -n "$prod_fp" ] || fail "fingerprint of $ADDONS/$MODULE is empty"
echo "Prod files: $(wc -l <<< "$prod_fp")"
if ! diff <(printf '%s\n' "$prod_fp") "$BASE_SHA" > /tmp/subscription_drift.txt; then
    cat /tmp/subscription_drift.txt
    fail "prod's $MODULE differs from the base commit (diff above, < = prod, > = git). Nothing changed. Reconcile first."
fi
echo "Prod code matches the base commit."
systemctl is-active --quiet odoo || fail "odoo is not running right now - investigate first"

# ---------------------------------------------------------------------------
step "2/6 Backup (pg_dump + filestore)"
sudo "$BACKUP_SCRIPT" || fail "backup script failed"
status=$(sudo cat "$BACKUP_STATUS")
echo "last_status: $status"
case "$status" in OK*) ;; *) fail "backup status is not OK" ;; esac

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
step "4/6 Swap code (old copy kept at $OLD_COPY)"
sudo mkdir -p "$(dirname "$OLD_COPY")"
sudo mv "$ADDONS/$MODULE" "$OLD_COPY" || fail "could not move the old module aside"
if ! sudo tar xzf "$TARBALL" -C "$ADDONS"; then
    sudo rm -rf "${ADDONS:?}/$MODULE"; sudo mv "$OLD_COPY" "$ADDONS/$MODULE"
    fail "tar extract failed; old code put back"
fi
sudo chown -R auditreelive:auditreelive "$ADDONS/$MODULE"
sudo ls -ld "$ADDONS/$MODULE"

restore_old_code() {
    sudo rm -rf "${ADDONS:?}/$MODULE"
    sudo mv "$OLD_COPY" "$ADDONS/$MODULE"
}

# ---------------------------------------------------------------------------
step "5/6 Stop Odoo, upgrade, start Odoo"
MARK=$(sudo wc -l < "$LOG")
sudo systemctl stop odoo
echo "Odoo stopped at $(date -u +%H:%M:%S) UTC. Upgrading (output goes to $LOG)..."
sudo -u auditreelive "$PY" "$ODOO_BIN" --config="$CONF" -d "$DB" \
    -u "$MODULE" --stop-after-init
rc=$?
version=$(sql "SELECT latest_version FROM ir_module_module WHERE name = '$MODULE'")
echo "upgrade exit code: $rc, $MODULE version now: $version"
echo "--- log lines from this run (errors, migration, load result) ---"
sudo tail -n +$((MARK + 1)) "$LOG" | grep -iE "ERROR|CRITICAL|Traceback|Modules loaded|migration|$MODULE" || true
echo "----------------------------------------------------------------"

if [ "$version" != "$NEW_VERSION" ]; then
    echo "Upgrade did not complete; the database is still at $version. Putting the old code back."
    restore_old_code
    sudo systemctl start odoo
    sleep 20
    systemctl is-active odoo
    fail "upgrade failed (exit $rc). Odoo is back as it was. Send the log lines above."
fi

echo "Reminder job off: $(sql "UPDATE ir_cron SET active = false WHERE $CRON_WHERE")"
sudo systemctl start odoo
echo "Waiting for Odoo to come up..."
sleep 20

# ---------------------------------------------------------------------------
step "6/6 Verify"
systemctl is-active odoo || fail "odoo did not start - run: sudo journalctl -u odoo -n 80"
code=$(curl -s -o /dev/null -w '%{http_code}' "$URL")
echo "GET $URL -> $code"
[ "$code" = "200" ] || echo "WARNING: expected 200. Retry in a minute; if still not 200, run: sudo journalctl -u odoo -n 80"
echo "Vendor Name filled: $(sql "SELECT count(*) FROM xn_subscription WHERE vendor_name IS NOT NULL") of $(sql "SELECT count(*) FROM xn_subscription") (expected 19 of 20)"
echo "Billing Company domain: $(sql "SELECT domain FROM ir_model_fields WHERE model = 'xn.subscription' AND name = 'vendor_id'")"
echo "Reminder job active (expect f): $(sql "SELECT active FROM ir_cron WHERE $CRON_WHERE")"
if [ "$rc" != "0" ]; then
    echo "NOTE: the version moved but the exit code was $rc - send the log lines above."
fi
printf '\nDONE. Old code kept at %s (delete after a few days).\n' "$OLD_COPY"
printf 'Check in the browser: Subscriptions list shows Vendor Name; Billing Company offers companies only.\n'
