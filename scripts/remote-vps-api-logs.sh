#!/usr/bin/env bash
# Uploaded from GitHub Actions and executed on the Hostinger VPS.
# Prints API logs only. Does not rebuild.
set -euo pipefail
cd /opt/muju-rocket
echo "HEAD=$(git rev-parse HEAD)"
echo "=== compose ps ==="
docker compose ps
echo "=== api logs ==="
docker compose logs --tail 400 api
echo "=== storage probe via python ==="
python3 - <<'PY'
import json, os, urllib.request
from pathlib import Path

def load_env(path):
    values = {}
    for raw in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        values[k.strip()] = v.strip().strip("'").strip('"')
    return values

env = load_env('/opt/muju-rocket/.env')
url = (env.get('SUPABASE_URL') or env.get('NEXT_PUBLIC_SUPABASE_URL') or '').rstrip('/')
key = env.get('SUPABASE_SERVICE_ROLE_KEY') or ''
if not url or not key:
    print('STORAGE_PROBE_SKIP missing url/key')
    raise SystemExit(0)

def call(method, path, data=None, headers=None):
    hdrs = {'apikey': key, 'Authorization': f'Bearer {key}'}
    if headers:
        hdrs.update(headers)
    body = data.encode() if isinstance(data, str) else data
    req = urllib.request.Request(url + path, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode('utf-8', 'replace')
    except Exception as exc:
        err = getattr(exc, 'read', lambda: b'')()
        code = getattr(exc, 'code', None)
        return code, (err.decode('utf-8', 'replace') if err else str(exc))

prefix = '1ae9a374-29b9-41c2-b55b-9c3f82dc1bb7/03f2c396-11c1-456b-b881-0e7d7b6e9089/'
status, body = call(
    'POST',
    '/storage/v1/object/list/rfq-files',
    json.dumps({'prefix': prefix, 'limit': 20}),
    {'Content-Type': 'application/json'},
)
print('STORAGE_LIST_STATUS', status)
print('STORAGE_LIST_BODY', body[:1200])
obj = prefix + '672be943274b434e8f4a0d96fac1ccc6.step'
status, body = call('GET', '/storage/v1/object/rfq-files/' + obj)
print('STORAGE_OBJECT_STATUS', status, 'bytes', len(body), 'head', body[:80].replace('\n', ' '))
status, body = call('GET', '/rest/v1/rfq_files?select=id,file_name,original_file_name,storage_path,cad_status,extraction_status,created_at&order=created_at.desc&limit=5')
print('RFQ_FILES_STATUS', status)
print('RFQ_FILES_BODY', body[:1200])
status, body = call('GET', '/rest/v1/quotation_scenarios?select=id&limit=1')
print('QUOTATION_SCENARIOS', status, body[:240])
status, body = call('GET', '/rest/v1/service_cases?select=id&limit=1')
print('SERVICE_CASES', status, body[:240])
PY
echo "api-logs-done $(git rev-parse HEAD)"
if [ -x scripts/remote-vps-openrouter-verify.sh ]; then
  echo "=== openrouter probe ==="
  bash scripts/remote-vps-openrouter-verify.sh probe || true
fi
