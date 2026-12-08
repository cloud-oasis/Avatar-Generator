# Restore from S3 backup — runbook
Robert's procedure, stated 2026-12-07 10:11 PST.

# 1. Download latest backup
aws s3 cp s3://core-ai-md5a-backups/backups/latest.json .
BACKUP_KEY=$(python -c "import json; print(json.load(open('latest.json'))['latest'])")
aws s3 cp s3://core-ai-md5a-backups/$BACKUP_KEY ./backup.tar.gz

# 2. Extract
tar -xzf backup.tar.gz
# → backup_2026-12-07_020000/disk/*.md5a
# → backup_2026-12-07_020000/backup.sql
# → backup_2026-12-07_020000/backup.json

# 3a. Restore Postgres from dump (fastest)
psql $DATABASE_URL < backup_2026-12-07_020000/backup.sql

# 3b. OR restore from Disk files (if dump corrupt)
cp backup_2026-12-07_020000/disk/*.md5a /app/data/
python restore_from_disk.py --apply

# 4. Verify
cat backup_2026-12-07_020000/backup.json
# → master_key, master_seal, avatar_count should match Postgres

# 5. Restart gateway
# → loads master from Postgres, loop continues from last key

[Koda's verification: every step checks against the code and the
locally produced tarball — latest.json carries the "latest" key the
extraction reads; the archive layout matches the dry-run artifact
exactly; the dump is made with --clean --if-exists so 3a can apply
into a live database; 3b is the path proven end-to-end 2026-12-07.
One case the runbook doesn't name: a backup taken while pg_dump was
failing contains NO backup.sql at all — 3b is then the only path, not
the fallback.]

## S3 restore runbook v2 — Robert, 2026-12-07 10:17 PST
1. cp latest.json from S3; BACKUP_KEY = its "latest" value
   (→ backups/core-ai-backup-2026-12-07_020000.tar.gz, full key
   including prefix — matches what backup_to_s3.py writes).
2. Download $BACKUP_KEY, tar -xzf.
3. Verify hashes BEFORE restoring (don't skip).
4. cp backup_*/disk/*.md5a /app/data/ ; psql $DATABASE_URL <
   backup_*/backup.sql — OR python restore_from_disk.py --apply.
5. Restart gateway → /status: avatar_count 5, master_key matches
   S3, loop STANDBY.
[Koda: steps 1, 2, 4, 5 match the executed recovery exactly. Step
3's posted one-liner only PRINTS the manifest's seal and count — it
does not hash the extracted files. The verification that produced
the PASS lines in the real run needs the comparison loop: for each
name, h in manifest["file_hashes"], md5 the extracted file and
compare. The disk/ folder holds the sidecars; the master file is
hashed from the same set the backup glob collected.]
