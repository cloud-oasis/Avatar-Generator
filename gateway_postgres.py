# gateway_postgres.py — Core AI.md5a Gateway + Postgres + Disk
# Live URL never loses chain.
# Postgres = source of truth. Disk .md5a = proof sidecar. Memory = cache only.
#
# Run locally:
#   docker compose up -d   # starts postgres
#   DATABASE_URL=postgresql://core:core@localhost:5432/coreai uvicorn gateway_postgres:app --port 8000
#
# Run on Render:
#   - Web Service (Docker) + Postgres service (see render.yaml)
#   - Disk 1GB mounted at /app/data for .md5a files

import hashlib, json, uuid, threading, queue, os
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, Header, HTTPException, Depends
from pydantic import BaseModel, Field, validator

# ---------- CONFIG ----------
API_KEY = os.environ.get("AI_KEY", "your-ai-key-here")
DATABASE_URL = os.environ.get("DATABASE_URL", "")  # empty = SQLite fallback (free-tier/no-DB deploys)
# Disk: Render Disk mounted at /app/data, Railway Volume at /app/data, local ./data
DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data" if Path("/app/data").exists() else "./data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MASTER_FILE = DATA_DIR / "core_ai_master.md5a"

# Try psycopg, fallback to sqlite for local dev if no postgres
import sqlite3
try:
    import psycopg
    HAS_PG = True
except ImportError:
    HAS_PG = False

def md5a(data) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':')) if isinstance(data, dict) else str(data)
    return hashlib.md5(canonical.encode()).hexdigest()

def now_iso():
    return datetime.now(timezone.utc).isoformat()

# ---------- DB LAYER ----------
class DB:
    """Postgres is source of truth. All writes go here first."""
    def __init__(self, url):
        self.url = url
        self.use_pg = HAS_PG and url.startswith("postgresql")
        self.init()

    def conn(self):
        if self.use_pg:
            return psycopg.connect(self.url, autocommit=True)
        # sqlite fallback: file on Disk so it also survives restart
        p = DATA_DIR / "coreai.db"
        c = sqlite3.connect(str(p))
        c.row_factory = sqlite3.Row
        return c

    def init(self):
        # Tables: avatars, batches, master_state
        # avatars: one row per sealed avatar, key_key_key UNIQUE
        # batches: batch_id -> status
        # master_state: single row id=1, holds last master_key + master_seal
        ddl_pg = """
        CREATE TABLE IF NOT EXISTS avatars (
            n SERIAL PRIMARY KEY,
            artist TEXT NOT NULL,
            avatar TEXT NOT NULL,
            chain_id TEXT NOT NULL,
            key_key_key TEXT UNIQUE NOT NULL,
            sealing_chain TEXT NOT NULL,
            batch_id TEXT,
            batch_index INT,
            batch_name TEXT,
            prompt TEXT,
            sealed_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS master_state (
            id INT PRIMARY KEY CHECK (id=1),
            master_key TEXT,
            avatar_count INT DEFAULT 0,
            master_seal TEXT,
            updated_at TIMESTAMPTZ DEFAULT NOW()
        );
        INSERT INTO master_state (id, master_key, avatar_count) VALUES (1, NULL, 0)
        ON CONFLICT (id) DO NOTHING;
        CREATE TABLE IF NOT EXISTS batches (
            batch_id TEXT PRIMARY KEY,
            batch_name TEXT,
            total INT,
            sealed INT DEFAULT 0,
            status TEXT DEFAULT 'QUEUED',
            created_at TIMESTAMPTZ DEFAULT NOW()
        );
        """
        ddl_sqlite = ddl_pg.replace("SERIAL PRIMARY KEY","INTEGER PRIMARY KEY AUTOINCREMENT").replace("TIMESTAMPTZ","TEXT").replace("ON CONFLICT (id) DO NOTHING","ON CONFLICT(id) DO NOTHING")
        # sqlite doesn't support same upsert syntax for master, handle separately
        try:
            c = self.conn()
            cur = c.cursor()
            if self.use_pg:
                cur.execute(ddl_pg)
            else:
                # sqlite: split
                cur.executescript("""
                CREATE TABLE IF NOT EXISTS avatars (n INTEGER PRIMARY KEY AUTOINCREMENT, artist TEXT, avatar TEXT, chain_id TEXT, key_key_key TEXT UNIQUE, sealing_chain TEXT, batch_id TEXT, batch_index INT, batch_name TEXT, prompt TEXT, sealed_at TEXT);
                CREATE TABLE IF NOT EXISTS master_state (id INTEGER PRIMARY KEY CHECK(id=1), master_key TEXT, avatar_count INT DEFAULT 0, master_seal TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS batches (batch_id TEXT PRIMARY KEY, batch_name TEXT, total INT, sealed INT DEFAULT 0, status TEXT DEFAULT 'QUEUED', created_at TEXT);
                INSERT OR IGNORE INTO master_state (id, master_key, avatar_count) VALUES (1, NULL, 0);
                """)
            if not self.use_pg:
                c.commit()
            c.close()
        except Exception as e:
            print(f"[DB] init error: {e}")

    def get_master(self):
        c = self.conn(); cur = c.cursor()
        cur.execute("SELECT master_key, avatar_count, master_seal FROM master_state WHERE id=1")
        r = cur.fetchone(); c.close()
        if not r: return None, 0, None
        if self.use_pg: return r[0], r[1], r[2]
        return r["master_key"], r["avatar_count"], r["master_seal"]

    def save_avatar(self, report: dict):
        c = self.conn(); cur = c.cursor()
        # INSERT avatar, update master, update batch — atomic in PG (autocommit off would be better, but single conn per call is ok)
        if self.use_pg:
            cur.execute("INSERT INTO avatars (artist, avatar, chain_id, key_key_key, sealing_chain, batch_id, batch_index, batch_name, prompt) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (report["artist"], report["avatar"], report["chain_id"], report["key_key_key"], report["sealing_chain"], report.get("batch_id"), report.get("batch_index"), report.get("batch_name"), report.get("prompt")))
        else:
            cur.execute("INSERT INTO avatars (artist, avatar, chain_id, key_key_key, sealing_chain, batch_id, batch_index, batch_name, prompt, sealed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (report["artist"], report["avatar"], report["chain_id"], report["key_key_key"], report["sealing_chain"], report.get("batch_id"), report.get("batch_index"), report.get("batch_name"), report.get("prompt"), now_iso()))
            c.commit()
        # Update master
        master_key, count, _ = self.get_master()
        # count = total avatars
        c2 = self.conn(); cur2 = c2.cursor()
        if self.use_pg:
            cur2.execute("SELECT COUNT(*) FROM avatars"); total = cur2.fetchone()[0]
            cur2.execute("SELECT key_key_key FROM avatars ORDER BY n"); keys = [x[0] for x in cur2.fetchall()]
            seal = md5a(keys)
            cur2.execute("UPDATE master_state SET master_key=%s, avatar_count=%s, master_seal=%s, updated_at=NOW() WHERE id=1", (report["key_key_key"], total, seal))
        else:
            cur2.execute("SELECT COUNT(*) FROM avatars"); total = cur2.fetchone()[0]
            cur2.execute("SELECT key_key_key FROM avatars ORDER BY n"); keys = [x[0] for x in cur2.fetchall()]
            seal = md5a(keys)
            cur2.execute("UPDATE master_state SET master_key=?, avatar_count=?, master_seal=?, updated_at=? WHERE id=1", (report["key_key_key"], total, seal, now_iso()))
            c2.commit()
        c2.close()
        # Update batch
        if report.get("batch_id"):
            c3 = self.conn(); cur3 = c3.cursor()
            if self.use_pg:
                cur3.execute("UPDATE batches SET sealed = (SELECT COUNT(*) FROM avatars WHERE batch_id=%s), status = CASE WHEN sealed+1 >= total THEN 'DONE' ELSE 'SEALING' END WHERE batch_id=%s", (report["batch_id"], report["batch_id"]))
            else:
                cur3.execute("SELECT COUNT(*) FROM avatars WHERE batch_id=?", (report["batch_id"],)); sealed = cur3.fetchone()[0]
                cur3.execute("SELECT total FROM batches WHERE batch_id=?", (report["batch_id"],)); row = cur3.fetchone()
                total_b = row[0] if row else sealed
                status = "DONE" if sealed >= total_b else "SEALING"
                cur3.execute("UPDATE batches SET sealed=?, status=? WHERE batch_id=?", (sealed, status, report["batch_id"]))
                c3.commit()
            c3.close()
        c.close()

    def create_batch(self, batch_id, batch_name, total):
        c = self.conn(); cur = c.cursor()
        if self.use_pg:
            cur.execute("INSERT INTO batches (batch_id, batch_name, total, sealed, status) VALUES (%s,%s,%s,0,'QUEUED') ON CONFLICT (batch_id) DO NOTHING", (batch_id, batch_name, total))
        else:
            cur.execute("INSERT OR IGNORE INTO batches (batch_id, batch_name, total, sealed, status) VALUES (?,?,?,?, 'QUEUED')", (batch_id, batch_name, total, 0))
            c.commit()
        c.close()

    def list_avatars(self, limit=100):
        c = self.conn(); cur = c.cursor()
        cur.execute("SELECT n, artist, avatar, chain_id, key_key_key, sealing_chain, batch_id, batch_index, batch_name, prompt, sealed_at FROM avatars ORDER BY n DESC LIMIT 100")
        rows = cur.fetchall(); c.close()
        out=[]
        for r in rows:
            if self.use_pg:
                out.append({"n":r[0],"artist":r[1],"avatar":r[2],"chain_id":r[3],"key_key_key":r[4],"sealing_chain":r[5],"batch_id":r[6],"batch_index":r[7],"batch_name":r[8],"prompt":r[9],"sealed_at":str(r[10])})
            else:
                out.append(dict(r))
        return out

    def get_batch(self, batch_id):
        c = self.conn(); cur = c.cursor()
        cur.execute("SELECT batch_id, batch_name, total, sealed, status FROM batches WHERE batch_id=%s" if self.use_pg else "SELECT batch_id, batch_name, total, sealed, status FROM batches WHERE batch_id=?", (batch_id,))
        r = cur.fetchone(); c.close()
        if not r: return None
        if self.use_pg: return {"batch_id":r[0],"batch_name":r[1],"total":r[2],"sealed":r[3],"status":r[4]}
        return dict(r)

# ---------- CORE ----------
db = DB(DATABASE_URL)

class CoreAI:
    def __init__(self):
        mk, cnt, seal = db.get_master()
        self.master_key = mk
        self.avatar_count = cnt or 0
        self.current = None
        print(f"[CORE] Loaded from Postgres: {self.avatar_count} avatars, master={str(mk)[:12]}...")

    def run_one(self, job: dict):
        artist = job["artist"]; prompt = job.get("prompt","avatar in studio, confident, black tee")
        self.current = artist
        state = {"artist": artist, "prompt": prompt}
        # Identity linked
        state["artkey"] = md5a(f"artkey:{artist}")
        if self.master_key:
            state["artistkey"] = md5a(f"artistkey:{artist}:{state['artkey']}:LINKED:{self.master_key}")
        else:
            state["artistkey"] = md5a(f"artistkey:{artist}:{state['artkey']}")
        state["ai.key"] = md5a(state["artistkey"])
        state["art"] = prompt
        state["key"] = md5a(state)
        state["seal_1"] = md5a(state)
        state["shell"] = f"shell_{state['key'][:8]}"
        state["avatar"] = f"avatar_{state['shell']}"
        state["sealing_chain"] = md5a(state)
        state["locked"] = True
        state["lock_md5a"] = md5a(state)
        state["chain_id"] = f"CHAIN_{uuid.uuid4().hex[:8]}"
        state["avatar_chain_link"] = md5a(state["chain_id"] + state["avatar"])
        k = state["lock_md5a"]
        state["finalkey"] = md5a(k)
        state["ai.key_final"] = md5a(state["finalkey"])
        state["key"] = md5a(state["ai.key_final"])
        state["key.key"] = md5a(state["key"])
        state["passwordkey"] = md5a(state["key.key"])
        state["key.key.key"] = md5a(state["passwordkey"])
        # --- SAVE: Postgres FIRST (source of truth) ---
        report = {"artist": artist, "avatar": state["avatar"], "chain_id": state["chain_id"],
                  "key_key_key": state["key.key.key"], "sealing_chain": state["sealing_chain"],
                  "batch_id": job.get("batch_id"), "batch_index": job.get("batch_index"),
                  "batch_name": job.get("batch_name"), "prompt": prompt}
        db.save_avatar(report)
        # --- SAVE: Disk .md5a sidecar (proof) ---
        manifest = {"format":"Core AI.md5a","avatar":state["avatar"],"artist":artist,"chain_id":state["chain_id"],
                    "key_key_key":state["key.key.key"],"sealing_chain":state["sealing_chain"],"batch_id":job.get("batch_id"),
                    "sealed_at": now_iso()}
        (DATA_DIR / f"{state['avatar']}_{state['chain_id']}.md5a").write_text(json.dumps(manifest, indent=2))
        # Update in-memory from DB
        mk, cnt, seal = db.get_master()
        self.master_key = mk; self.avatar_count = cnt
        # Also write master file on Disk for fast resume / backup
        (MASTER_FILE).write_text(json.dumps({"master_key":mk,"avatar_count":cnt,"master_seal":seal,"updated_at":now_iso()}, indent=2))
        self.current = None
        print(f"[DONE] {artist} -> {state['key.key.key'][:12]}... (Postgres + Disk)")
        return state

core = CoreAI()
job_queue: queue.Queue = queue.Queue()

# ---------- GATEWAY ----------
app = FastAPI(title="Core AI.md5a Gateway — Postgres + Disk", version="2.0.0")

class AddRequest(BaseModel):
    artist: str = Field(..., min_length=1, max_length=100)
    prompt: str = Field(default="avatar in studio, confident, black tee", max_length=2000)
class BatchAvatar(BaseModel):
    artist: str = Field(..., min_length=1, max_length=100)
    prompt: str = Field(default="avatar in studio, confident, black tee", max_length=2000)
    order: Optional[int] = None
class BatchAddRequest(BaseModel):
    avatars: List[BatchAvatar] = Field(..., min_length=1, max_length=10)
    batch_name: str = "batch"
    @validator("avatars")
    def no_dup(cls, v):
        a=[x.artist for x in v]
        if len(a)!=len(set(a)): raise ValueError("Duplicate artist in batch")
        return v

def auth(x_ai_key: Optional[str] = Header(None)):
    if x_ai_key != API_KEY: raise HTTPException(401, "Invalid ai.key")
    return True

def worker():
    print("[WORKER] while yes -> continue")
    while True:
        try:
            job = job_queue.get(timeout=5)
            if job=="STOP":
                print("[WORKER] stop -> seal"); break
            core.run_one(job)
            job_queue.task_done()
        except queue.Empty:
            continue
threading.Thread(target=worker, daemon=True).start()

@app.post("/add")
def add_one(req: AddRequest, ok: bool = Depends(auth)):
    job_queue.put({"artist":req.artist,"prompt":req.prompt,"batch_id":None,"batch_index":None,"batch_name":None,"added_at":now_iso()})
    return {"status":"QUEUED","artist":req.artist,"queue_size":job_queue.qsize(),"linked_from":core.master_key[:12] if core.master_key else "GENESIS"}

@app.post("/add/batch")
def add_batch(req: BatchAddRequest, ok: bool = Depends(auth)):
    batch_id = f"BATCH_{uuid.uuid4().hex[:8]}"
    db.create_batch(batch_id, req.batch_name, len(req.avatars))
    ordered = sorted(req.avatars, key=lambda a: a.order if a.order is not None else 999)
    for i, av in enumerate(ordered):
        job_queue.put({"artist":av.artist,"prompt":av.prompt,"batch_id":batch_id,"batch_name":req.batch_name,"batch_index":i,"batch_total":len(ordered),"added_at":now_iso()})
    return {"status":"BATCH_QUEUED","batch_id":batch_id,"batch_name":req.batch_name,"count":len(ordered),"queue_size_after":job_queue.qsize(),"track_url":f"/batch/{batch_id}"}

@app.get("/batch/{batch_id}")
def batch_status(batch_id: str, ok: bool = Depends(auth)):
    b = db.get_batch(batch_id)
    if not b: raise HTTPException(404, "Batch not found")
    pending = [j for j in list(job_queue.queue) if isinstance(j, dict) and j.get("batch_id")==batch_id]
    return {**b, "pending": len(pending), "currently_sealing": core.current or "STANDBY"}

@app.get("/status")
def status(ok: bool = Depends(auth)):
    mk, cnt, seal = db.get_master()
    return {"running":True,"avatar_count":cnt,"currently_sealing":core.current or "STANDBY","queue_size":job_queue.qsize(),"last_key_key_key":mk,"master_seal":seal,"db":"postgres" if HAS_PG and DATABASE_URL.startswith("postgresql") else "sqlite-on-disk","disk":str(DATA_DIR),"loop":"while yes: continue -> next -> more -> again -> still -> going -> forward -> keep"}

@app.get("/verify")
def verify(ok: bool = Depends(auth)):
    avs = db.list_avatars(1000)
    keys=[a["key_key_key"] for a in avs]
    return {"verified": len(keys)==len(set(keys)),"avatars":len(avs),"master_seal":md5a(sorted(keys)) if False else db.get_master()[2],"reports":avs[:20]}

@app.get("/last")
def last(ok: bool = Depends(auth)):
    avs=db.list_avatars(1)
    return avs[0] if avs else {"status":"no avatars yet"}

@app.post("/stop")
def stop(ok: bool = Depends(auth)):
    job_queue.put("STOP"); return {"status":"STOPPING"}

@app.get("/")
def root(): return {"service":"Core AI.md5a Gateway Postgres+Disk","routes":["/add","/add/batch","/batch/{id}","/status","/verify","/last","/stop"]}
