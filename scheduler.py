# scheduler.py — Run backup daily inside gateway process (no external cron needed)
# Add to gateway_postgres.py: threading.Thread(target=daily_backup_loop, daemon=True).start()
import os, time, threading
from datetime import datetime

def daily_backup_loop():
    # Run once at startup (after 60s), then every 24h
    time.sleep(60)
    while True:
        try:
            print(f"[SCHEDULER] Daily backup starting at {datetime.now().isoformat()}")
            # Import here to avoid circular import
            import backup_to_s3
            backup_to_s3.run_backup(dry_run=False, include_postgres=True)
            print("[SCHEDULER] Daily backup done. Sleeping 24h.")
        except Exception as e:
            print(f"[SCHEDULER] Backup failed: {e}. Will retry in 1h.")
            time.sleep(3600)
            continue
        time.sleep(24*3600)

# In gateway_postgres.py, add:
# from scheduler import daily_backup_loop
# threading.Thread(target=daily_backup_loop, daemon=True).start()
