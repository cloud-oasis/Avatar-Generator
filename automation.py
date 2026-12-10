# automation.py — All-in-one automation runner for Core AI.md5a
# Run as: python automation.py --loop  (or via Render Cron / GitHub Actions)
# Does: health check -> backup if due -> token budget alert -> restore dry-run check
import os, json, time, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:8000")
AI_KEY = os.environ.get("AI_KEY", "")
TOKEN_BUDGET = int(os.environ.get("TOKEN_BUDGET", "100000"))

def call(path):
    import urllib.request
    req = urllib.request.Request(f"{GATEWAY}{path}", headers={"x-ai-key": AI_KEY})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}

def health():
    s = call("/status")
    t = call("/tokens")
    print(f"[HEALTH {datetime.now(timezone.utc).isoformat()}] status={s.get('avatar_count')} avatars, queue={s.get('queue_size')}, sealing={s.get('currently_sealing')}")
    print(f"[TOKENS] total={t.get('total_tokens')} cost=${t.get('est_cost_usd')} avg={t.get('avg_tokens_per_avatar')}")
    if t.get("total_tokens",0) > TOKEN_BUDGET:
        print(f"[ALERT] Token budget exceeded! {t.get('total_tokens')} > {TOKEN_BUDGET}")
        # TODO: send Slack / email / Discord webhook via WEBHOOK_URL
        wh = os.environ.get("WEBHOOK_URL")
        if wh:
            import urllib.request
            data = json.dumps({"text": f"⚠️ Core AI Token Budget Exceeded: {t.get('total_tokens')} > {TOKEN_BUDGET}, cost ${t.get('est_cost_usd')}"}).encode()
            urllib.request.urlopen(urllib.request.Request(wh, data=data, headers={"Content-Type":"application/json"}), timeout=5)
    return s, t

def backup_if_due():
    # Run backup if last backup > 24h ago - check S3 latest.json
    print("[BACKUP] Running backup_to_s3.py --run")
    r = subprocess.run([sys.executable, "backup_to_s3.py", "--run"], capture_output=True, text=True)
    print(r.stdout[-2000:]); print(r.stderr[-500:] if r.stderr else "")
    return r.returncode==0

def restore_dry_run():
    print("[RESTORE-CHECK] Dry-run restore from Disk")
    r = subprocess.run([sys.executable, "restore_from_disk.py", "--dry-run"], capture_output=True, text=True)
    print(r.stdout[-2000:])
    return "DRY-RUN" in r.stdout or "Would restore" in r.stdout

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("--loop", action="store_true"); ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    def once():
        health(); backup_if_due(); restore_dry_run()
    if args.loop:
        while True:
            try: once()
            except Exception as e: print(f"[ERROR] {e}")
            print("[SLEEP] 1h until next cycle"); time.sleep(3600)
    else:
        once()
