# backup.sh — run daily
tar -czf backup_$(date +%Y-%m-%d).tar.gz /app/data/*.md5a
# Upload to S3 / R2 / GitHub releases
# With this, even both-wiped = restore from backup tarball → restore_from_disk.py
