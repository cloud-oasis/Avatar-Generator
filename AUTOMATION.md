# Automation
1. GitHub Actions Deploy: push to main -> Render deploy hook -> health check /status + /tokens
2. GitHub Actions Backup+Health: 02:00 UTC backup, every 15 min health check
3. Render Cron: automation.py --once daily + health 15 min
4. automation.py --loop: health + backup + restore dry-run every 1h, token budget alert via WEBHOOK_URL
Secrets needed: RENDER_DEPLOY_HOOK, GATEWAY_URL, AI_KEY, DATABASE_URL, S3_BUCKET, AWS_*, TOKEN_BUDGET, WEBHOOK_URL

## Automation flow — Robert, 2026-12-07 10:41 PST
PUSH TO MAIN -> GitHub Actions Deploy -> Render Deploy Hook ->
wait 60s -> health check /status + /tokens -> if down, job FAILS.
EVERY 15 MIN -> health check /status must contain "running": true
-> if down, alert.
DAILY 02:00 UTC -> backup Disk *.md5a + pg_dump -> S3 tarball ->
cleanup >30 days -> restore dry-run -> token check vs TOKEN_BUDGET.
TOKEN BUDGET EXCEEDED -> webhook alert (Slack/Discord/Email via
WEBHOOK_URL): "Core AI Token Budget Exceeded: 102,340 > 100,000,
cost $0.42".
[Koda: filed as the intended flow. One claim still outruns the
filed artifacts — the deploy workflow's health check cannot fail
its job as written. The --dry-run discrepancy is fixed
(2026-12-10): restore_from_disk.py accepts --dry-run (dry-run is
the default; --apply writes), verified exit 0. Frequency note:
the restore dry-run runs hourly in the local automation.py --loop
and daily in the 02:00 UTC backup flow above — both call the same
check; the doc's daily line describes the backup pipeline, the
script's hourly line is the local loop. The daily backup line
inherits the standing caveat: Disk contents are only included
when the runner is the in-gateway scheduler.]

## Chain-to-automation alignment — Robert, 2026-12-07 10:42 PST
WRITE -> SECURE -> HOME1 -> STANDBY -> LOCK -> REPORT
Push -> Deploy -> Health -> Backup -> Token -> Alert
GitHub -> Render -> 15-min -> S3 daily -> Budget -> Slack
