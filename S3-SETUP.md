# S3 backup bucket — setup runbook
Robert's commands, stated 2026-12-07 10:11 PST.

# 1. Create private bucket with versioning + encryption
aws s3 mb s3://core-ai-md5a-backups --region us-west-2
aws s3api put-bucket-versioning --bucket core-ai-md5a-backups \
  --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket core-ai-md5a-backups \
  --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'

# 2. IAM user — ONLY this bucket, no other access
# Policy: s3:PutObject, s3:GetObject, s3:ListBucket, s3:DeleteObject
#         on arn:aws:s3:::core-ai-md5a-backups/*

# 3. Env vars (Render / Railway / GitHub Secrets)
S3_BUCKET=core-ai-md5a-backups
AWS_REGION=us-west-2
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
DATABASE_URL=postgresql://...
DATA_DIR=/app/data
BACKUP_RETENTION_DAYS=30

[Koda's notes: the CLI commands are correct as written, and the env
list matches exactly what backup_to_s3.py reads. Two precisions for
when the IAM policy is written for real: ListBucket must be granted
on the bucket ARN itself (arn:aws:s3:::core-ai-md5a-backups), while
Put/Get/DeleteObject go on the object ARN (…/*) — a policy that puts
ListBucket only on /* silently breaks listing, which both the
retention cleanup and --list rely on. And DeleteObject belongs in the
policy (it is here) — the earlier BACKUP.md list omitted it, but
cleanup_old deletes expired backups.]
