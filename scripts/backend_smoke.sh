#!/usr/bin/env bash
# Smoke-test Voltronite running locally: the exact endpoints the 21.30 client
# hits through Midnight's redirect.
set -euo pipefail
PORT="${1:-3551}"
BASE="http://127.0.0.1:${PORT}"

fail=0
check() {
  local label="$1" url="$2"
  code=$(curl -s -o /tmp/smoke.out -w "%{http_code}" "$url")
  size=$(stat -c%s /tmp/smoke.out)
  echo "[SMOKE] $label -> HTTP $code ($size B)"
  [ "$code" = "200" ] || fail=1
}

check "root" "$BASE/"
check "distribution points" "$BASE/launcher/api/public/distributionpoints"

ASSETS_JSON=$(curl -s "$BASE/launcher/api/public/assets/Android/4fe75bbc5a674f4f9b356b5c90567da5/FortniteClient")
MANIFEST_PATH=$(echo "$ASSETS_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["items"]["MANIFEST"]["path"])')
echo "[SMOKE] assets(Android) manifest path: $MANIFEST_PATH"
echo "$MANIFEST_PATH" | grep -q "uSY0dcxa1F3PGeD9PkOWJ7h1GeJCLg.manifest" || {
  echo "[SMOKE] FAIL: manifest path is not the 21.30 hash"; fail=1; }

check "21.30 manifest (as served to client)" "$BASE/Builds/Fortnite/Content/CloudDir/uSY0dcxa1F3PGeD9PkOWJ7h1GeJCLg.manifest"
python3 -c "
import hashlib
got = hashlib.sha1(open('/tmp/smoke.out','rb').read()).hexdigest()
print('[SMOKE] served manifest sha1:', got)" || fail=1

check "lightswitch" "$BASE/lightswitch/api/service/Fortnite/status"

if [ $fail -ne 0 ]; then echo "[SMOKE] RESULT: FAIL"; exit 1; fi
echo "[SMOKE] RESULT: PASS"
