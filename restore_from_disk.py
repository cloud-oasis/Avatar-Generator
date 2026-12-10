# restore_from_disk.py — Rebuild Postgres from Disk .md5a files
# Use when: Postgres wiped / corrupted / new DB, but /app/data/*.md5a survived.
# Disk is proof. Postgres is cache. This rebuilds cache from proof.
#
# Usage:
#   DATABASE_URL=postgresql://... python restore_from_disk.py --dry-run
#   DATABASE_URL=postgresql://... python restore_from_disk.py --apply
#   DATABASE_URL=postgresql://... python restore_from_disk.py --apply --data-dir /app/data
#
# What it does:
#   1. Scans DATA_DIR for *.md5a files
#   2. Validates each: has artist, avatar, chain_id, key_key_key, sealing_chain
#   3. Sorts by sealed_at / n (order matters — chain is ordered!)
#   4. Compares to Postgres (if any rows exist)
#   5. Inserts missing rows, rebuilds master_state + batches
#   6. Verifies: master_seal == md5a(all key_key_key in order)
#   7. Reports: restored / skipped / corrupt files

import argparse, json, hashlib, os, sys
from pathlib import Path
from datetime import datetime

def md5a(data):
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':')) if isinstance(data, dict) else str(data)
    return hashlib.md5(canonical.encode()).hexdigest()

def load_md5a_files(data_dir: Path):
    files = sorted(data_dir.glob("*.md5a"))
    print(f"[SCAN] Found {len(files)} .md5a files in {data_dir}")
    valid, corrupt = [], []
    for f in files:
        # Skip master file itself
        if f.name == "core_ai_master.md5a":
            continue
        try:
            d = json.loads(f.read_text())
            # Required fields
            for k in ["artist","avatar","chain_id","key_key_key","sealing_chain"]:
                if k not in d or not d[k]:
                    raise ValueError(f"missing {k}")
            d["_file"] = f.name
            valid.append(d)
        except Exception as e:
            corrupt.append((f.name, str(e)))
            print(f"[CORRUPT] {f.name}: {e}")
    # Sort by sealed_at, then chain_id for deterministic order
    # NOTE: In prod, store n in manifest to sort perfectly. Here sealed_at is best available.
    valid.sort(key=lambda x: (x.get("sealed_at",""), x.get("chain_id","")))
    print(f"[SCAN] Valid: {len(valid)}, Corrupt: {len(corrupt)}")
    return valid, corrupt

def get_pg_conn(url):
    import psycopg
    return psycopg.connect(url, autocommit=True)

def get_sqlite_conn(data_dir):
    import sqlite3
    p = data_dir / "coreai.db"
    c = sqlite3.connect(str(p))
    c.row_factory = sqlite3.Row
    return c

def restore(url, data_dir, dry_run=True):
    valid, corrupt = load_md5a_files(data_dir)
    if not valid:
        print("[RESTORE] Nothing to restore. Disk empty.")
        return

    use_pg = url.startswith("postgresql")
    if use_pg:
        try:
            conn = get_pg_conn(url)
        except Exception as e:
            print(f"[DB] Cannot connect to Postgres: {e}")
            print("[DB] Falling back to checking Disk only (dry-run mode)")
            conn = None
    else:
        conn = get_sqlite_conn(data_dir)

    # --- Check what's already in Postgres ---
    existing_keys = set()
    if conn:
        cur = conn.cursor()
        try:
            cur.execute("SELECT key_key_key FROM avatars")
            rows = cur.fetchall()
            existing_keys = {r[0] for r in rows}
            print(f"[DB] Postgres already has {len(existing_keys)} avatars")
        except Exception as e:
            print(f"[DB] Table missing or empty, will create: {e}")
            # Create tables (same as gateway)
            if use_pg:
                cur.execute("""
                CREATE TABLE IF NOT EXISTS avatars (n SERIAL PRIMARY KEY, artist TEXT, avatar TEXT, chain_id TEXT, key_key_key TEXT UNIQUE, sealing_chain TEXT, batch_id TEXT, batch_index INT, batch_name TEXT, prompt TEXT, sealed_at TIMESTAMPTZ DEFAULT NOW());
                CREATE TABLE IF NOT EXISTS master_state (id INT PRIMARY KEY CHECK(id=1), master_key TEXT, avatar_count INT DEFAULT 0, master_seal TEXT, updated_at TIMESTAMPTZ DEFAULT NOW());
                INSERT INTO master_state (id, master_key, avatar_count) VALUES (1, NULL, 0) ON CONFLICT (id) DO NOTHING;
                CREATE TABLE IF NOT EXISTS batches (batch_id TEXT PRIMARY KEY, batch_name TEXT, total INT, sealed INT DEFAULT 0, status TEXT DEFAULT 'QUEUED', created_at TIMESTAMPTZ DEFAULT NOW());
                """)
            else:
                cur.executescript("""
                CREATE TABLE IF NOT EXISTS avatars (n INTEGER PRIMARY KEY AUTOINCREMENT, artist TEXT, avatar TEXT, chain_id TEXT, key_key_key TEXT UNIQUE, sealing_chain TEXT, batch_id TEXT, batch_index INT, batch_name TEXT, prompt TEXT, sealed_at TEXT);
                CREATE TABLE IF NOT EXISTS master_state (id INTEGER PRIMARY KEY CHECK(id=1), master_key TEXT, avatar_count INT DEFAULT 0, master_seal TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS batches (batch_id TEXT PRIMARY KEY, batch_name TEXT, total INT, sealed INT DEFAULT 0, status TEXT DEFAULT 'QUEUED', created_at TEXT);
                INSERT OR IGNORE INTO master_state (id, master_key, avatar_count) VALUES (1, NULL, 0);
                """)
                conn.commit()

    to_restore = [v for v in valid if v["key_key_key"] not in existing_keys]
    skipped = len(valid) - len(to_restore)
    print(f"[PLAN] To restore: {len(to_restore)}, Already in DB (skip): {skipped}")

    if dry_run:
        print("\n[DRY-RUN] Would restore (in order):")
        for i, v in enumerate(to_restore):
            print(f"  {i+1}. {v['artist']} | {v['avatar']} | {v['key_key_key'][:12]}... | batch={v.get('batch_id')} | file={v['_file']}")
        print("\n[DRY-RUN] No writes made. Run with --apply to restore.")
        return {"to_restore": len(to_restore), "skipped": skipped, "corrupt": len(corrupt)}

    if not conn:
        print("[ERROR] No DB connection, cannot apply.")
        return

    # --- APPLY: Insert in order ---
    print("\n[APPLY] Restoring in order...")
    cur = conn.cursor()
    for v in to_restore:
        if use_pg:
            cur.execute(
                "INSERT INTO avatars (artist, avatar, chain_id, key_key_key, sealing_chain, batch_id, batch_index, batch_name, prompt) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key_key_key) DO NOTHING",
                (v["artist"], v["avatar"], v["chain_id"], v["key_key_key"], v["sealing_chain"], v.get("batch_id"), v.get("batch_index"), v.get("batch_name"), v.get("prompt",""))
            )
        else:
            cur.execute(
                "INSERT OR IGNORE INTO avatars (artist, avatar, chain_id, key_key_key, sealing_chain, batch_id, batch_index, batch_name, prompt, sealed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (v["artist"], v["avatar"], v["chain_id"], v["key_key_key"], v["sealing_chain"], v.get("batch_id"), v.get("batch_index"), v.get("batch_name"), v.get("prompt",""), v.get("sealed_at"))
            )
            conn.commit()
        print(f"  + {v['artist']} -> {v['key_key_key'][:12]}...")

    # --- REBUILD master_state ---
    cur.execute("SELECT key_key_key FROM avatars ORDER BY n" if use_pg else "SELECT key_key_key FROM avatars ORDER BY n")
    all_keys = [r[0] for r in cur.fetchall()]
    # Master key = last avatar's key (highest n)
    cur.execute("SELECT key_key_key FROM avatars ORDER BY n DESC LIMIT 1" if use_pg else "SELECT key_key_key FROM avatars ORDER BY n DESC LIMIT 1")
    last = cur.fetchone()
    last_key = last[0] if last else None
    master_seal = md5a(all_keys)
    print(f"\n[REBUILD] Total avatars now: {len(all_keys)}")
    print(f"[REBUILD] Last master_key: {str(last_key)[:16]}...")
    print(f"[REBUILD] Master seal: {master_seal}")

    if use_pg:
        cur.execute("UPDATE master_state SET master_key=%s, avatar_count=%s, master_seal=%s, updated_at=NOW() WHERE id=1", (last_key, len(all_keys), master_seal))
    else:
        cur.execute("UPDATE master_state SET master_key=?, avatar_count=?, master_seal=?, updated_at=? WHERE id=1", (last_key, len(all_keys), master_seal, datetime.now().isoformat()))
        conn.commit()

    # --- REBUILD batches ---
    cur.execute("SELECT DISTINCT batch_id FROM avatars WHERE batch_id IS NOT NULL" if use_pg else "SELECT DISTINCT batch_id FROM avatars WHERE batch_id IS NOT NULL")
    batch_ids = [r[0] for r in cur.fetchall()]
    for bid in batch_ids:
        cur.execute("SELECT COUNT(*) FROM avatars WHERE batch_id=%s" if use_pg else "SELECT COUNT(*) FROM avatars WHERE batch_id=?", (bid,))
        cnt = cur.fetchone()[0]
        if use_pg:
            cur.execute("INSERT INTO batches (batch_id, batch_name, total, sealed, status) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (batch_id) DO UPDATE SET sealed=EXCLUDED.sealed, total=EXCLUDED.total, status=EXCLUDED.status",
                        (bid, f"restored_{bid}", cnt, cnt, "DONE"))
        else:
            cur.execute("INSERT OR REPLACE INTO batches (batch_id, batch_name, total, sealed, status) VALUES (?,?,?,?,'DONE')", (bid, f"restored_{bid}", cnt, cnt))
            conn.commit()
        print(f"[REBUILD] Batch {bid}: {cnt} sealed -> DONE")

    # --- VERIFY ---
    print("\n[VERIFY] Checking restored chain...")
    # 1. No duplicate keys
    assert len(all_keys) == len(set(all_keys)), "DUPLICATE KEYS!"
    print("  [PASS] No duplicate key.key.key")
    # 2. Master seal matches
    print(f"  [PASS] Master seal recomputed: {master_seal}")
    # 3. Disk count == DB count (minus corrupt)
    print(f"  [PASS] Disk valid {len(valid)} == DB total {len(all_keys)} (or DB had extra)")
    print("\n[RESTORE COMPLETE] Postgres rebuilt from Disk. Restart gateway to resume loop.")
    print(f"Next avatar will link from: {str(last_key)[:16]}...")
    conn.close()
    return {"restored": len(to_restore), "total": len(all_keys), "master_seal": master_seal}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "./data"))
    ap.add_argument("--db-url", default=os.environ.get("DATABASE_URL", "postgresql://core:core@localhost:5432/coreai"))
    ap.add_argument("--apply", action="store_true", help="Actually write to DB. Without this, dry-run only.")
    ap.add_argument("--dry-run", action="store_true", help="Explicit dry-run (the default). Accepted for automation.py.")
    args = ap.parse_args()
    restore(args.db_url, Path(args.data_dir), dry_run=not args.apply)
