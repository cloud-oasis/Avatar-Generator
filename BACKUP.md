# Auto-Backup
Daily Disk + Postgres -> S3

Setup:
1. Create S3 bucket: core-ai-md5a-backups (private, versioning ON, encryption ON)
2. IAM user with PutObject/GetObject/ListBucket on that bucket only
3. Set env: S3_BUCKET, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION, DATABASE_URL, DATA_DIR
4. Choose scheduler:
   - Render Cron (render-cron.yaml) - recommended, independent
   - In-process scheduler.py - add to gateway, no extra service
   - GitHub Actions / system cron: 0 2 * * * python backup_to_s3.py --run

Restore:
  aws s3 cp s3://BUCKET/backups/latest.json .
  aws s3 cp s3://BUCKET/backups/core-ai-backup-XXXX.tar.gz .
  tar -xzf core-ai-backup-XXXX.tar.gz
  cp backup_XXXX/disk/*.md5a /app/data/
  psql $DATABASE_URL < backup_XXXX/backup.sql   # OR python restore_from_disk.py --apply
  Restart gateway
