# backup_to_s3.py — Daily Auto-Backup: Disk + Postgres -> S3
# Runs daily (cron / Render Cron / Railway Cron). Also callable from gateway /backup endpoint.
#
# What it backs up:
#   1. Disk: /app/data/*.md5a  (proof files, one per avatar)
#   2. Disk: /app/data/core_ai_master.md5a (master seal)
#   3. Postgres: full pg_dump (avatars + master_state + batches) -> backup.sql
#   4. Manifest: backup.json with counts, master_key, master_seal, hashes
#
# Restore from backup:
#   1. Download tarball from S3 -> extract to /app/data
#   2. psql $DATABASE_URL < backup.sql  OR  python restore_from_disk.py --apply
#   3. Restart gateway -> loop resumes
#
# Env:
#   S3_BUCKET=core-ai-md5a-backups
#   S3_PREFIX=backups/  (default)
#   AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION=us-west-2
#   DATABASE_URL=postgresql://...
#   DATA_DIR=/app/data
#   BACKUP_RETENTION_DAYS=30  (auto-delete old backups in S3)
#
# Usage:
#   python backup_to_s3.py --dry-run
#   python backup_to_s3.py --run
#   python backup_to_s3.py --run --no-postgres   # Disk only
#   python backup_to_s3.py --list                 # list backups in S3
#   python backup_to_s3.py --restore 2026-12-07   # download + extract that date

import argparse, hashlib, json, os, subprocess, tarfile, tempfile, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

def md5_file(p: Path) -> str:
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()

def log(msg): print(f"[BACKUP {datetime.now(timezone.utc).isoformat()}] {msg}")

def get_s3_client():
    try:
        import boto3
        return boto3.client("s3",
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
            region_name=os.environ.get("AWS_REGION", "us-west-2"))
    except ImportError:
        log("boto3 not installed. pip install boto3")
        sys.exit(1)

def dump_postgres(db_url: str, out_path: Path) -> bool:
    """pg_dump to file. Returns True if ok."""
    log(f"Dumping Postgres -> {out_path.name}")
    # pg_dump needs DATABASE_URL as env or --dbname
    # Use pg_dump with --no-owner --clean for portable restore
    env = os.environ.copy()
    try:
        result = subprocess.run(
            ["pg_dump", "--no-owner", "--clean", "--if-exists", "-f", str(out_path), db_url],
            capture_output=True, text=True, timeout=300, env=env)
        if result.returncode != 0:
            log(f"pg_dump failed: {result.stderr[:500]}")
            # Fallback: try via python (avatars table only) if pg_dump not available
            return False
        log(f"Postgres dump ok: {out_path.stat().st_size} bytes")
        return True
    except FileNotFoundError:
        log("pg_dump not found. Install postgresql-client or use --no-postgres mode.")
        return False
    except Exception as e:
        log(f"pg_dump error: {e}")
        return False

def create_backup(data_dir: Path, db_url: str, include_postgres: bool = True, tmpdir: Path = None):
    """Create tarball + manifest in tmpdir, return paths."""
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    work = Path(tmpdir or tempfile.mkdtemp()) / f"backup_{date_str}"
    work.mkdir(parents=True, exist_ok=True)
    log(f"Work dir: {work}")

    # 1. Copy Disk .md5a files
    md5a_files = sorted(data_dir.glob("*.md5a"))
    disk_dir = work / "disk"
    disk_dir.mkdir()
    for f in md5a_files:
        import shutil; shutil.copy(f, disk_dir / f.name)
    log(f"Disk: copied {len(md5a_files)} .md5a files")

    # 2. Postgres dump
    pg_ok = False
    pg_path = work / "backup.sql"
    if include_postgres and db_url:
        pg_ok = dump_postgres(db_url, pg_path)
        if not pg_ok:
            log("WARNING: Postgres dump failed, backup will be Disk-only. Fix pg_dump to get full backup.")
    else:
        log("Postgres dump skipped (--no-postgres)")

    # 3. Manifest
    # Read master file if exists
    master = {}
    mf = data_dir / "core_ai_master.md5a"
    if mf.exists():
        try: master = json.loads(mf.read_text())
        except: pass
    # Also try to read master from Postgres via manifest? Already in master file.
    manifest = {
        "format": "Core AI.md5a Backup v1",
        "backed_up_at": datetime.now(timezone.utc).isoformat(),
        "date": date_str,
        "disk_md5a_count": len(md5a_files),
        "disk_md5a_files": [f.name for f in md5a_files],
        "postgres_dump_ok": pg_ok,
        "postgres_dump_file": "backup.sql" if pg_ok else None,
        "master_key": master.get("master_key"),
        "avatar_count": master.get("avatar_count"),
        "master_seal": master.get("master_seal"),
        "data_dir": str(data_dir),
    }
    # Hash each md5a file for integrity check on restore
    manifest["file_hashes"] = {f.name: md5_file(disk_dir / f.name) for f in md5a_files}
    (work / "backup.json").write_text(json.dumps(manifest, indent=2))
    log(f"Manifest: {manifest['avatar_count']} avatars, master_seal={str(manifest['master_seal'])[:12]}...")

    # 4. Tarball
    tar_path = Path(tempfile.gettempdir()) / f"core-ai-backup-{date_str}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tar:
        tar.add(work, arcname=f"backup_{date_str}")
    log(f"Tarball: {tar_path} ({tar_path.stat().st_size} bytes)")
    return tar_path, manifest, work

def upload_to_s3(tar_path: Path, manifest: dict, bucket: str, prefix: str):
    s3 = get_s3_client()
    date_str = manifest["date"]
    key = f"{prefix.rstrip('/')}/core-ai-backup-{date_str}.tar.gz"
    log(f"Uploading to s3://{bucket}/{key}")
    s3.upload_file(str(tar_path), bucket, key)
    # Also upload latest.json pointer for easy restore
    latest_key = f"{prefix.rstrip('/')}/latest.json"
    s3.put_object(Bucket=bucket, Key=latest_key, Body=json.dumps({"latest": key, "manifest": manifest}, indent=2).encode())
    log(f"Uploaded. Latest pointer: s3://{bucket}/{latest_key}")
    return key

def cleanup_old(bucket: str, prefix: str, retention_days: int):
    s3 = get_s3_client()
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    log(f"Cleanup: deleting backups older than {retention_days} days (before {cutoff.date()})")
    paginator = s3.get_paginator("list_objects_v2")
    deleted = 0
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix.rstrip('/') + "/"):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith("latest.json"): continue
            if obj["LastModified"] < cutoff:
                log(f"  Delete old: {obj['Key']}")
                s3.delete_object(Bucket=bucket, Key=obj["Key"])
                deleted += 1
    log(f"Cleanup done: deleted {deleted}")

def run_backup(dry_run=False, include_postgres=True):
    data_dir = Path(os.environ.get("DATA_DIR", "./data"))
    db_url = os.environ.get("DATABASE_URL", "")
    bucket = os.environ.get("S3_BUCKET", "")
    prefix = os.environ.get("S3_PREFIX", "backups/")
    retention = int(os.environ.get("BACKUP_RETENTION_DAYS", "30"))
    if not bucket and not dry_run:
        log("ERROR: S3_BUCKET not set. Set S3_BUCKET env or use --dry-run to test locally.")
        return
    tar_path, manifest, work = create_backup(data_dir, db_url, include_postgres)
    if dry_run:
        log(f"[DRY-RUN] Would upload {tar_path} to s3://{bucket}/{prefix}")
        log(f"[DRY-RUN] Manifest: {json.dumps(manifest, indent=2)[:800]}...")
        return {"tarball": str(tar_path), "manifest": manifest, "dry_run": True}
    key = upload_to_s3(tar_path, manifest, bucket, prefix)
    cleanup_old(bucket, prefix, retention)
    log(f"[DONE] Backup complete: s3://{bucket}/{key}")
    # Optional: keep local copy? Delete tmp tar to save disk
    # tar_path.unlink(missing_ok=True)
    return {"s3_key": key, "manifest": manifest}

def list_backups():
    bucket = os.environ.get("S3_BUCKET",""); prefix=os.environ.get("S3_PREFIX","backups/")
    s3=get_s3_client()
    paginator=s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix.rstrip('/')+"/"):
        for obj in page.get("Contents",[]):
            print(f"{obj['LastModified']}  {obj['Size']:>10} bytes  s3://{bucket}/{obj['Key']}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-postgres", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        list_backups()
    elif args.run or args.dry_run:
        run_backup(dry_run=args.dry_run, include_postgres=not args.no_postgres)
    else:
        ap.print_help()
