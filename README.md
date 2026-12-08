# Postgres + Disk Deploy
1. docker compose up -d  (local) OR Render deploy with render.yaml (creates Postgres + Disk)
2. Set AI_KEY env
3. Test: curl /status with x-ai-key
Postgres = source of truth. Disk .md5a = proof. Memory = cache only.
Restart / sleep / redeploy -> worker reloads master from Postgres, continues from last key.key.key.
