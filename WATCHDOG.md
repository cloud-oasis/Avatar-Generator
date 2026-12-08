# watchdog.md5a
Run: python watchdog.md5a --loop --interval 30 --auto-redeploy
Or as Render Worker (render-cron-watchdog.yaml) - always on, separate from gateway.
Checks every 30s: gateway, queue stuck, tokens, disk vs postgres, S3 freshness, chain integrity.
Actions: auto-redeploy after 3 fails, auto-backup if S3 stale >26h, webhook alerts.

## Watch topology — Robert, 2026-12-07 10:48 PST
CLIENT -> GATEWAY -> POSTGRES + DISK -> S3 BACKUP, with WATCHDOG
watching all three layers every 30s; fixes: redeploy / backup /
alert.
[Koda: accurate as the design summary. Its watch over the gateway
and Postgres (via the API) is topology-independent; its watch over
Disk and S3 is real only when co-located with the disk and
credentialed for the bucket, per the standing notes.]
